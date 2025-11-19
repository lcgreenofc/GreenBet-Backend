import os, time, requests, json, sqlite3, secrets, random, hashlib
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title='GreenBet Backend - Full')
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])

DB = os.path.join(os.path.dirname(__file__), 'greenbet.db')

def get_db():
    conn = sqlite3.connect(DB, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db(); cur = conn.cursor()
    cur.execute('''CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE, password_hash TEXT, balance REAL DEFAULT 0.0)''')
    cur.execute('''CREATE TABLE IF NOT EXISTS bets (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, game TEXT, stake REAL, result TEXT, outcome REAL, timestamp INTEGER)''')
    cur.execute('''CREATE TABLE IF NOT EXISTS transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, type TEXT, amount REAL, timestamp INTEGER, metadata TEXT)''')
    cur.execute('''CREATE TABLE IF NOT EXISTS kyc (user_id INTEGER PRIMARY KEY, status TEXT DEFAULT "pending", info TEXT)''')
    conn.commit(); conn.close()

init_db()

TOKENS = {}

def hash_pwd(p): return hashlib.sha256(p.encode()).hexdigest()

class RegisterIn(BaseModel):
    username: str
    password: str

class LoginIn(BaseModel):
    username: str
    password: str

class BetIn(BaseModel):
    token: str
    amount: float
    extras: dict = {}

def update_balance(user_id, delta):
    conn = get_db(); cur = conn.cursor()
    cur.execute('UPDATE users SET balance = balance + ? WHERE id=?', (delta, user_id)); conn.commit()
    cur.execute('SELECT balance FROM users WHERE id=?', (user_id,))
    return cur.fetchone()['balance']

@app.post('/api/register')
def register(data: RegisterIn):
    conn = get_db(); cur = conn.cursor()
    try:
        cur.execute('INSERT INTO users (username, password_hash, balance) VALUES (?,?,?)', (data.username, hash_pwd(data.password), 100.0))
        conn.commit()
        return {'ok': True, 'msg': 'registered'}
    except Exception as e:
        raise HTTPException(status_code=400, detail='username taken')

@app.post('/api/login')
def login(data: LoginIn):
    conn = get_db(); cur = conn.cursor()
    cur.execute('SELECT id, password_hash FROM users WHERE username=?', (data.username,))
    user = cur.fetchone()
    if not user or user['password_hash'] != hash_pwd(data.password):
        raise HTTPException(status_code=401, detail='invalid credentials')
    token = secrets.token_hex(24)
    TOKENS[token] = user['id']
    return {'token': token}

def get_user_by_token(token: str):
    uid = TOKENS.get(token)
    if not uid: return None
    conn = get_db(); cur = conn.cursor()
    cur.execute('SELECT id, username, balance FROM users WHERE id=?', (uid,))
    return cur.fetchone()

@app.get('/api/me')
def me(token: str):
    user = get_user_by_token(token)
    if not user: raise HTTPException(status_code=401, detail='invalid token')
    return {'id': user['id'], 'username': user['username'], 'balance': user['balance']}

@app.post('/api/game/dice')
def play_dice(b: BetIn):
    user = get_user_by_token(b.token)
    if not user: raise HTTPException(status_code=401, detail='invalid token')
    if b.amount <= 0 or b.amount > user['balance']: raise HTTPException(status_code=400, detail='invalid amount')
    target = int(b.extras.get('target', 6))
    roll = random.randint(1,6)
    win = b.amount * 5.0 if roll==target else 0.0
    net = win - b.amount; new_balance = update_balance(user['id'], net)
    conn = get_db(); cur = conn.cursor(); cur.execute('INSERT INTO bets (user_id, game, stake, result, outcome, timestamp) VALUES (?,?,?,?,?)', (user['id'],'dice',b.amount,str(roll),net,int(time.time()))); conn.commit()
    return {'roll': roll, 'win': win, 'balance': new_balance}

@app.post('/api/game/crash')
def play_crash(b: BetIn):
    user = get_user_by_token(b.token)
    if not user: raise HTTPException(status_code=401, detail='invalid token')
    if b.amount <= 0 or b.amount > user['balance']: raise HTTPException(status_code=400, detail='invalid amount')
    crash = round(random.random()*19.0 + 1.0, 2)
    cashout = float(b.extras.get('cashout', 1.0))
    win = b.amount * cashout if cashout <= crash else 0.0
    net = win - b.amount; new_balance = update_balance(user['id'], net)
    conn = get_db(); cur = conn.cursor(); cur.execute('INSERT INTO bets (user_id, game, stake, result, outcome, timestamp) VALUES (?,?,?,?,?)', (user['id'],'crash',b.amount,str({'crash':crash,'cashout':cashout}),net,int(time.time()))); conn.commit()
    return {'crash': crash, 'cashout': cashout, 'win': win, 'balance': new_balance}

@app.post('/api/deposit_create_mp')
def create_mp_payment(token: str, amount: float):
    user = get_user_by_token(token)
    if not user: raise HTTPException(status_code=401, detail='invalid token')
    if amount <= 0: raise HTTPException(status_code=400, detail='invalid amount')
    access_token = os.environ.get('MERCADOPAGO_ACCESS_TOKEN')
    if not access_token: raise HTTPException(status_code=500, detail='missing MERCADOPAGO_ACCESS_TOKEN')
    base = 'https://api.mercadopago.com'
    headers = {'Authorization': f'Bearer {access_token}', 'Content-Type':'application/json'}
    payload = {
        'transaction_amount': float(amount),
        'payment_method_id': 'pix',
        'payer': {'email': f'user{user["id"]}@greenbet.local'},
        'description': f'GreenBet deposit user {user["id"]}',
        'external_reference': f'GNB-{user["id"]}-{int(time.time())}'
    }
    r = requests.post(base + '/v1/payments', json=payload, headers=headers, timeout=15)
    if r.status_code >= 400:
        raise HTTPException(status_code=502, detail='mercadopago error: ' + r.text)
    data = r.json()
    conn = get_db(); cur = conn.cursor(); cur.execute('INSERT INTO transactions (user_id,type,amount,timestamp,metadata) VALUES (?,?,?,?,?)', (user['id'],'deposit_pending',amount,int(time.time()),json.dumps(data))); conn.commit()
    return {'payment': data}

@app.post('/api/webhook/mercadopago')
async def mp_webhook(request: Request):
    data = await request.json()
    try:
        if 'type' in data and data['type']=='payment':
            payment_id = data.get('data',{}).get('id')
            access_token = os.environ.get('MERCADOPAGO_ACCESS_TOKEN'); base='https://api.mercadopago.com'
            if payment_id and access_token:
                r = requests.get(base + f'/v1/payments/{payment_id}', headers={'Authorization':f'Bearer {access_token}'}, timeout=10)
                if r.status_code==200:
                    p = r.json()
                    status = p.get('status')
                    ext = p.get('external_reference','')
                    if ext.startswith('GNB-'):
                        parts = ext.split('-')
                        try:
                            uid = int(parts[1])
                            amount = float(p.get('transaction_amount',0))
                            if status in ('approved','paid'):
                                update_balance(uid, amount)
                                conn = get_db(); cur = conn.cursor(); cur.execute('INSERT INTO transactions (user_id,type,amount,timestamp,metadata) VALUES (?,?,?,?,?)', (uid,'deposit',amount,int(time.time()),json.dumps(p))); conn.commit()
                        except Exception as e:
                            print('parse ext error',e)
                    return {'ok':True}
    except Exception as e:
        print('webhook error', e)
    return {'ok':True}

def check_admin(key):
    return key == os.environ.get('GREENBET_ADMIN_KEY','adminkey123')

@app.get('/api/admin/users')
def admin_list_users(admin_key: str):
    if not check_admin(admin_key): raise HTTPException(status_code=401, detail='unauthorized')
    conn = get_db(); cur = conn.cursor(); cur.execute('SELECT id,username,balance FROM users'); return {'users':[dict(x) for x in cur.fetchall()]}

@app.post('/api/admin/set_balance')
def admin_set_balance(admin_key: str, user_id: int, balance: float):
    if not check_admin(admin_key): raise HTTPException(status_code=401, detail='unauthorized')
    conn = get_db(); cur = conn.cursor(); cur.execute('UPDATE users SET balance=? WHERE id=?',(balance,user_id)); conn.commit(); return {'ok':True}

@app.get('/api/admin/transactions')
def admin_transactions(admin_key: str, limit: int = 100):
    if not check_admin(admin_key): raise HTTPException(status_code=401, detail='unauthorized')
    conn = get_db(); cur = conn.cursor(); cur.execute('SELECT * FROM transactions ORDER BY id DESC LIMIT ?',(limit,)); return {'transactions':[dict(x) for x in cur.fetchall()]}

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=8000)
