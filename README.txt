GreenBet Backend - Full (Ready for deployment)
=============================================
This backend implements:
- User registration/login (simple token)
- Games: dice, crash (demo algorithms)
- Deposit flow via Mercado Pago (PIX) using /api/deposit_create_mp
- Webhook endpoint: /api/webhook/mercadopago to receive notifications
- Admin endpoints to list users, set balance, view transactions
- SQLite database (greenbet.db)

SETUP (local test):
1) Install: pip install -r requirements.txt
2) Set environment variables:
   - MERCADOPAGO_ACCESS_TOKEN (from Mercado Pago production credentials)
   - GREENBET_ADMIN_KEY (choose a secure key)
3) Run: uvicorn main:app --reload --host 0.0.0.0 --port 8000
4) Endpoints:
   - POST /api/register {username,password}
   - POST /api/login {username,password} -> {token}
   - POST /api/deposit_create_mp?token=...&amount=... -> creates PIX payment via MercadoPago API
   - POST /api/webhook/mercadopago (configure in MercadoPago notifications)

DEPLOY (Render):
- Create a new Web Service on Render, connect to GitHub repo (this project)
- Build Command: pip install -r requirements.txt
- Start Command: uvicorn main:app --host 0.0.0.0 --port $PORT
- Set environment variables on Render dashboard (MERCADOPAGO_ACCESS_TOKEN, GREENBET_ADMIN_KEY)

SECURITY NOTES:
- This is a demo-ready backend. For production, add:
  * Proper authentication (JWT with refresh tokens)
  * HTTPS enforced (Render provides)
  * Verification of webhook signatures
  * Use PostgreSQL instead of SQLite
  * Rate limiting, input validation, logging, backups
