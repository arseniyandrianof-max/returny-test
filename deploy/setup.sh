#!/usr/bin/env bash
set -euo pipefail

# returny VPS deployment script
# Usage: DOMAIN=returny.example.com bash setup.sh

if [ -z "${DOMAIN:-}" ]; then
    echo "Usage: DOMAIN=your.domain.com bash setup.sh"
    exit 1
fi

EMAIL="${EMAIL:-admin@$DOMAIN}"
ADMIN_TOKEN="${ADMIN_TOKEN:-$(openssl rand -base64 32)}"
REPO="https://github.com/arseniyandrianof-max/returny-test.git"
APP_DIR="/opt/returny"

echo "=== returny deployment ==="
echo "  Domain: $DOMAIN"
echo "  Email:  $EMAIL"
echo ""

# 1. System packages
echo "[1/7] Installing system packages..."
apt-get update -qq
apt-get install -y -qq docker.io docker-compose-v2 git ufw > /dev/null 2>&1
systemctl enable --now docker

# 2. Firewall
echo "[2/7] Configuring firewall..."
ufw allow OpenSSH > /dev/null 2>&1
ufw allow 80/tcp > /dev/null 2>&1
ufw allow 443/tcp > /dev/null 2>&1
ufw --force enable > /dev/null 2>&1

# 3. Clone repo
echo "[3/7] Cloning repository..."
if [ -d "$APP_DIR" ]; then
    cd "$APP_DIR" && git pull -q
else
    git clone -q "$REPO" "$APP_DIR"
fi
cd "$APP_DIR"

# 4. Copy deploy files into repo (they'll be in deploy/ alongside portal/ and store-helper/)
echo "[4/7] Preparing configuration..."

# Replace domain placeholder in nginx config
sed -i "s/DOMAIN_PLACEHOLDER/$DOMAIN/g" deploy/nginx/app.conf

# Create .env file
cat > .env <<ENVEOF
DOMAIN=$DOMAIN
ADMIN_TOKEN=$ADMIN_TOKEN
PRICE_RUB=299.00
YOOKASSA_SHOP_ID=0
YOOKASSA_SECRET_KEY=placeholder_change_me
ENVEOF

# 5. Get initial SSL certificate (before starting nginx with SSL)
echo "[5/7] Obtaining SSL certificate..."

# Start nginx temporarily with HTTP-only config for ACME challenge
cat > /tmp/nginx-init.conf <<'INITEOF'
server {
    listen 80;
    server_name _;
    location /.well-known/acme-challenge/ { root /var/www/certbot; }
    location / { return 200 'ok'; }
}
INITEOF

docker run -d --name nginx-init \
    -p 80:80 \
    -v /tmp/nginx-init.conf:/etc/nginx/conf.d/default.conf:ro \
    -v returny_certbot-webroot:/var/www/certbot \
    nginx:alpine > /dev/null 2>&1

sleep 2

docker run --rm \
    -v returny_certbot-etc:/etc/letsencrypt \
    -v returny_certbot-var:/var/lib/letsencrypt \
    -v returny_certbot-webroot:/var/www/certbot \
    certbot/certbot certonly \
    --webroot -w /var/www/certbot \
    --email "$EMAIL" \
    --agree-tos --no-eff-email \
    -d "$DOMAIN" \
    --non-interactive

docker stop nginx-init > /dev/null 2>&1
docker rm nginx-init > /dev/null 2>&1

# 6. Build and start the application
echo "[6/7] Building application (this takes a few minutes)..."
docker compose -f deploy/docker-compose.yml --env-file .env build --quiet
docker compose -f deploy/docker-compose.yml --env-file .env up -d

# 7. Set up automatic SSL renewal
echo "[7/7] Configuring SSL renewal cron..."
(crontab -l 2>/dev/null | grep -v certbot; echo "0 3 * * * cd $APP_DIR && docker compose -f deploy/docker-compose.yml exec -T certbot certbot renew --quiet && docker compose -f deploy/docker-compose.yml exec -T nginx nginx -s reload") | crontab -

echo ""
echo "=== Deployment complete ==="
echo ""
echo "  Site:        https://$DOMAIN"
echo "  iPhone flow: https://$DOMAIN/iphone"
echo "  Admin token: $ADMIN_TOKEN"
echo ""
echo "  To view logs:    cd $APP_DIR && docker compose -f deploy/docker-compose.yml logs -f app"
echo "  To restart:      cd $APP_DIR && docker compose -f deploy/docker-compose.yml restart"
echo "  To update:       cd $APP_DIR && git pull && docker compose -f deploy/docker-compose.yml up -d --build"
echo ""
echo "  Note: Update .env with real YooKassa credentials when ready for payments."
