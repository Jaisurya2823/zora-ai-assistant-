# Zora Production Deployment

This guide describes an initial production deployment. Zora's REST API does not include authentication or authorization, so public exposure requires an external authentication and network-control layer.

## 1. Host Requirements

- Linux host with systemd
- Python 3.10 or newer
- Dedicated service account
- Persistent disk for the SQLite database and workspace
- TLS certificate and reverse proxy
- Outbound network access to configured providers

Before deployment, place dependencies and service configuration outside user-writable directories where practical.

## 2. Configure Secrets

Deploy a copied `.env.example` with restricted permissions:

```bash
sudo install -d -m 750 /opt/zora
sudo install -m 600 /dev/null /opt/zora/.env
sudo nano /opt/zora/.env
sudo chown root:zora /opt/zora/.env
```

Set a real `GROQ_API_KEY` and only the optional integration values in use. The service must be able to read the environment file.

Recommended baseline:

```dotenv
GROQ_API_KEY=gsk_replace_me
GROQ_MODEL=openai/gpt-oss-120b
GROQ_BASE_URL=https://api.groq.com/openai/v1
ZORA_WORKSPACE=/var/lib/zora/workspace
API_HOST=127.0.0.1
API_PORT=8000
LOG_LEVEL=INFO
```

## 3. Install as a Service

```bash
chmod +x deploy/install.sh
./deploy/install.sh
sudo nano /opt/zora/.env
sudo systemctl start zora
sudo systemctl enable zora
sudo systemctl status zora
journalctl -u zora -f
```

Verify the health endpoint locally:

```bash
curl http://127.0.0.1:8000/health
```

The default systemd unit binds to `0.0.0.0:8000` only if `API_HOST` has not been changed. In a production setup, bind to loopback and use the reverse proxy.

## 4. Reverse Proxy and Authentication

Place Zora behind Nginx or another reverse proxy that provides:

- HTTPS/TLS termination
- Authentication or mTLS
- Request size limits
- Rate limiting
- Timeouts
- Restricted source IP ranges, if applicable
- Security headers

Forward requests to `127.0.0.1:8000`. Do not proxy `/docs` to public users unless it is intentionally required and access-controlled.

Block the API at the firewall when a proxy is in use.

## 5. Backups

Back up the configured workspace directory, especially `zora.db`, with the service stopped or through a SQLite-safe backup process. Test restoration periodically.

Before an upgrade:

```bash
sudo systemctl stop zora
sudo tar -C /var/lib/zora -czf zora-backup-$(date +%F).tar.gz workspace
sudo systemctl start zora
```

Retain backups under encryption and with access limited to operators.

## 6. Updates

1. Back up the workspace.
2. Review changes and dependency updates.
3. Stop Zora or deploy with a rolling process.
4. Install dependencies in the existing virtual environment.
5. Start Zora and verify `/health`.
6. Review systemd logs for startup or database errors.

```bash
sudo systemctl stop zora
sudo -u zora /opt/zora/venv/bin/pip install -r /opt/zora/requirements.txt
sudo systemctl start zora
sudo systemctl status zora
```

## 7. Monitoring and Operations

- Monitor `/health` and dependency/provider failures.
- Monitor disk usage in the workspace and database.
- Ship and retain service logs according to policy.
- Redact message content and credentials from logs and traces.
- Alert on repeated restarts, 5xx responses, and unavailable external providers.
- Use a log retention period compatible with privacy requirements.

Useful commands:

```bash
sudo systemctl status zora
journalctl -u zora --since "1 hour ago"
journalctl -u zora -f
sudo systemctl restart zora
```

## 8. WhatsApp and Telegram

Telegram uses outbound polling and does not require an inbound webhook endpoint.

WhatsApp uses `POST /whatsapp/webhook` for messages and `GET /whatsapp/webhook` for Meta verification. It must be exposed through HTTPS at:

```text
https://your-domain.example/whatsapp/webhook
```

Keep `WHATSAPP_VERIFY_TOKEN` private and configure only one sender phone number ID and access token per deployment.
