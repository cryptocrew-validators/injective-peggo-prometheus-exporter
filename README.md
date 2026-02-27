# Injective Peggo Orchestrator Prometheus Exporter

Prometheus exporter for Injective validators running the Peggy (Peggo) bridge orchestrator. Exposes metrics for batch status, valset nonces, bonded status, and INJ/ETH balances.

## Metrics

| Metric | Description |
|--------|-------------|
| `inj_batch_pending` | Batch pending flag (1 if exists, else 0) |
| `inj_validator_bonded` | Validator bonded status (1 bonded, 0 unbonded) |
| `inj_orchestrator_balance_inj` | Orchestrator INJ balance (base units) |
| `inj_orchestrator_balance_eth` | Orchestrator ETH balance (wei) |
| `inj_event_nonce_chain` | Chain last observed event nonce |
| `inj_event_nonce_orchestrator` | Orchestrator last claimed event nonce |
| `inj_event_nonce_diff` | Event nonce lag (chain - orchestrator) |
| `inj_valset_nonce_latest` | Latest valset nonce |
| `inj_valset_nonce_observed` | Last observed valset nonce |
| `inj_valset_nonce_diff` | Valset nonce lag (latest - observed) |

All metrics include labels: `orchestrator_name`, `inj_orchestrator_inj_address`, `inj_orchestrator_eth_address`.

## Quick Start

### 1. Configuration

Copy the example config and edit:

```bash
cp config.example.yaml config.yaml
```

Edit `config.yaml` and add your orchestrator(s):

```yaml
orchestrators:
  - orchestrator_name: "my_validator"
    inj_orchestrator_inj_address: "inj1xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
```

Optionally set `eth_rpc_url` for ETH balance metrics (Infura, Alchemy, or your own node).

### 2. Run Locally

```bash
pip install -r requirements.txt
python exporter.py
```

Metrics available at `http://localhost:9001/metrics`.

### 3. Run with Docker

Create your config first, then:

```bash
cp config.example.yaml config.yaml
# Edit config.yaml with your orchestrator addresses
docker compose up -d
```

Or build and run manually (mount your config):

```bash
cp config.example.yaml config.yaml
# Edit config.yaml
docker build -t injective-peggo-exporter .
docker run -p 9001:9001 -v $(pwd)/config.yaml:/app/config.yaml:ro injective-peggo-exporter
```

## Configuration

| Option | Env variable | Default |
|--------|--------------|---------|
| Config file path | `CONFIG_PATH` | `config.yaml` |
| Injective LCD | `INJ_LCD` | `https://lcd.injective.network` |
| Ethereum RPC | `ETH_RPC_URL` | (empty, skips ETH balance) |
| Exporter port | `PORT` | `9001` |
| Scrape interval (s) | `SCRAPE_INTERVAL_S` | `60` |
| Request timeout (s) | `REQUEST_TIMEOUT_S` | `15` |

Environment variables override values from the config file.

## Prometheus Scrape Config

```yaml
scrape_configs:
  - job_name: 'injective-peggo'
    static_configs:
      - targets: ['localhost:9001']
    scrape_interval: 60s
```

## License

MIT
