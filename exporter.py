"""
Injective Peggy (Peggo) Orchestrator Prometheus Exporter.

Exposes metrics for Injective validators running the Peggy bridge orchestrator,
including batch status, valset nonces, bonded status, and balances.
"""

import os
import time
import requests
from prometheus_client import start_http_server, Gauge

# ---------------------------
# Metrics
# ---------------------------

LABELS = ['orchestrator_name', 'inj_orchestrator_inj_address', 'inj_orchestrator_eth_address']

INJ_BATCH_PENDING = Gauge('inj_batch_pending', 'Token transfer batch pending for orchestrator (1 yes, 0 no)', LABELS)
INJ_VALIDATOR_BONDED = Gauge('inj_validator_bonded', 'Validator bonded status (1 bonded, 0 unbonded)', LABELS)
INJ_ORCHESTRATOR_BALANCE_INJ = Gauge('inj_orchestrator_balance_inj', 'Orchestrator INJ balance in base units', LABELS)
INJ_ORCHESTRATOR_BALANCE_ETH = Gauge('inj_orchestrator_balance_eth', 'Orchestrator ETH balance in wei', LABELS)

# Event nonce metrics
INJ_EVENT_NONCE_CHAIN = Gauge('inj_event_nonce_chain', 'Last event nonce observed on chain', LABELS)
INJ_EVENT_NONCE_ORCHESTRATOR = Gauge('inj_event_nonce_orchestrator', 'Last event nonce claimed by orchestrator', LABELS)
INJ_EVENT_NONCE_DIFF = Gauge('inj_event_nonce_diff', 'Event nonce lag: chain minus orchestrator', LABELS)

# Valset nonce metrics
INJ_VALSET_NONCE_LATEST = Gauge('inj_valset_nonce_latest', 'Latest valset nonce on chain', LABELS)
INJ_VALSET_NONCE_OBSERVED = Gauge('inj_valset_nonce_observed', 'Last observed valset nonce on chain', LABELS)
INJ_VALSET_NONCE_DIFF = Gauge('inj_valset_nonce_diff', 'Valset nonce lag: latest minus observed', LABELS)


def _load_config():
    """Load config from YAML file and environment variables."""
    import yaml

    config_path = os.environ.get('CONFIG_PATH', 'config.yaml')
    defaults = {
        'inj_lcd': 'https://lcd.injective.network',
        'orchestrators': [],
        'eth_rpc_url': '',
        'request_timeout_s': 15,
        'port': 9001,
        'scrape_interval_s': 60,
    }

    if os.path.exists(config_path):
        with open(config_path) as f:
            file_cfg = yaml.safe_load(f) or {}
        defaults.update(file_cfg)

    return {
        'inj_lcd': os.environ.get('INJ_LCD', defaults['inj_lcd']),
        'orchestrators': defaults['orchestrators'],
        'eth_rpc_url': os.environ.get('ETH_RPC_URL', defaults.get('eth_rpc_url', '')),
        'request_timeout_s': int(os.environ.get('REQUEST_TIMEOUT_S', defaults['request_timeout_s'])),
        'port': int(os.environ.get('PORT', defaults['port'])),
        'scrape_interval_s': int(os.environ.get('SCRAPE_INTERVAL_S', defaults['scrape_interval_s'])),
    }


CONFIG = _load_config()

# ---------------------------
# Helpers
# ---------------------------

def _safe_int(x, default=0):
    try:
        return int(x)
    except Exception:
        return default

def _looks_like_eth(addr: str) -> bool:
    return isinstance(addr, str) and addr.startswith("0x") and len(addr) == 42

def _extract_eth_map_from_module_state(module_state_json: dict) -> dict:
    """
    Build {orchestrator_inj_address: eth_address} from /peggy/v1/module_state.
    Defensive walker because LCD JSON shapes vary.
    """
    eth_map = {}
    orch_keys = {"orchestrator", "orchestrator_address", "orchestratoraddress"}
    eth_keys = {"eth_address", "ethaddress", "ethereum_address", "ethereumaddress"}

    def walk(obj):
        if isinstance(obj, dict):
            orch_val = None
            eth_val = None

            for k, v in obj.items():
                lk = k.lower()
                if lk in orch_keys or "orchestrator" in lk:
                    if isinstance(v, str) and v.startswith("inj"):
                        orch_val = v
                if lk in eth_keys or (("eth" in lk or "ethereum" in lk) and isinstance(v, str)):
                    if _looks_like_eth(v):
                        eth_val = v

            if orch_val and eth_val:
                eth_map[orch_val] = eth_val

            for v in obj.values():
                walk(v)

        elif isinstance(obj, list):
            for it in obj:
                walk(it)

    walk(module_state_json)
    return eth_map

def _is_missing_previous_claim_bonded_error(resp: requests.Response) -> bool:
    """
    Detect:
    {"code":2, "message":"... missing previous claim ... ensure validator has bonded ...", ...}
    """
    try:
        j = resp.json()
    except Exception:
        return False

    code = j.get("code")
    msg = (j.get("message") or "").lower()
    return (
        code == 2
        and "missing previous claim" in msg
        and "ensure validator has bonded" in msg
    )

def _fetch_inj_bank_balance_base_units(inj_address: str) -> int:
    """
    Return bank balance amount for INJ denom.
    Returns 0 if not found or on error.
    """
    try:
        r = requests.get(
            f"{CONFIG['inj_lcd']}/cosmos/bank/v1beta1/balances/{inj_address}",
            timeout=CONFIG['request_timeout_s'],
        )
        r.raise_for_status()
        balances = r.json().get("balances", []) or []
        by_denom = {b.get("denom"): b.get("amount") for b in balances if isinstance(b, dict)}
        amt = by_denom.get("inj")
        return int(amt) if amt is not None else 0
    except Exception as e:
        print(f"    Injective bank balance error for {inj_address}: {e}")
        return 0

def _eth_rpc_get_balance_wei(eth_address: str) -> int:
    """
    Query Ethereum JSON-RPC eth_getBalance, returns wei int.
    If eth_rpc_url is empty, returns 0 (skipped).
    """
    if not CONFIG['eth_rpc_url']:
        print("    ETH_RPC_URL not set; skipping ETH balance.")
        return 0
    if not _looks_like_eth(eth_address):
        return 0

    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "eth_getBalance",
        "params": [eth_address, "latest"],
    }
    try:
        r = requests.post(CONFIG['eth_rpc_url'], json=payload, timeout=CONFIG['request_timeout_s'])
        r.raise_for_status()
        j = r.json()
        if "error" in j:
            raise RuntimeError(j["error"])
        return int(j["result"], 16)
    except Exception as e:
        print(f"    ETH balance error for {eth_address}: {e}")
        return 0

def _get_latest_valset_nonce(ms: dict) -> int:
    # Based on your observed shape: ms["state"]["valsets"] is a list, index 0 is latest.
    try:
        valsets = ms.get("state", {}).get("valsets", []) or []
        if not valsets:
            return 0
        return _safe_int(valsets[0].get("nonce"), 0)
    except Exception:
        return 0

def _get_observed_valset_nonce(ms: dict) -> int:
    try:
        return _safe_int(ms.get("state", {}).get("last_observed_valset", {}).get("nonce"), 0)
    except Exception:
        return 0

# ---------------------------
# Checks
# ---------------------------

def check_injective_orchestrators():
    print('Starting to check Injective Orchestrators...')

    lon = None
    eth_map = {}

    latest_valset_nonce = 0
    observed_valset_nonce = 0
    valset_diff = 0

    # Fetch module_state once
    try:
        state_response = requests.get(
            f"{CONFIG['inj_lcd']}/peggy/v1/module_state",
            timeout=CONFIG['request_timeout_s'],
        )
        state_response.raise_for_status()
        ms = state_response.json()

        lon = ms.get("state", {}).get("last_observed_nonce")
        eth_map = _extract_eth_map_from_module_state(ms)

        latest_valset_nonce = _get_latest_valset_nonce(ms)
        observed_valset_nonce = _get_observed_valset_nonce(ms)
        valset_diff = max(0, latest_valset_nonce - observed_valset_nonce)

        print(
            "Injective module_state "
            f"last_observed_nonce={lon}; eth_map_entries={len(eth_map)}; "
            f"valset_latest={latest_valset_nonce}; valset_observed={observed_valset_nonce}; diff={valset_diff}"
        )
    except Exception as e:
        print(f"Injective module_state error occurred: {e}")

    for orch in CONFIG['orchestrators']:
        orch_name = orch.get('orchestrator_name', orch.get('label', 'unknown'))
        inj_addr = orch.get('inj_orchestrator_inj_address') or orch.get('inj_orchestrator_address') or orch.get('inj_address')
        if not inj_addr:
            print(f"  Skipping orchestrator {orch_name}: missing inj_orchestrator_inj_address")
            continue
        eth_addr = eth_map.get(inj_addr, "unknown")

        print(f'  Checking orchestrator={orch_name} inj_orchestrator_inj_address={inj_addr} inj_orchestrator_eth_address={eth_addr}')

        # bind labeled metrics
        labels = dict(orchestrator_name=orch_name, inj_orchestrator_inj_address=inj_addr, inj_orchestrator_eth_address=eth_addr)

        batch_pending_m = INJ_BATCH_PENDING.labels(**labels)
        event_nonce_chain_m = INJ_EVENT_NONCE_CHAIN.labels(**labels)
        event_nonce_orch_m = INJ_EVENT_NONCE_ORCHESTRATOR.labels(**labels)
        event_nonce_diff_m = INJ_EVENT_NONCE_DIFF.labels(**labels)
        bonded_m = INJ_VALIDATOR_BONDED.labels(**labels)
        bal_inj_m = INJ_ORCHESTRATOR_BALANCE_INJ.labels(**labels)
        bal_eth_m = INJ_ORCHESTRATOR_BALANCE_ETH.labels(**labels)
        valset_nonce_latest_m = INJ_VALSET_NONCE_LATEST.labels(**labels)
        valset_nonce_observed_m = INJ_VALSET_NONCE_OBSERVED.labels(**labels)
        valset_nonce_diff_m = INJ_VALSET_NONCE_DIFF.labels(**labels)

        # defaults so series always exists
        bonded_m.set(0)
        event_nonce_orch_m.set(0)

        # balances (base units)
        bal_inj_m.set(_fetch_inj_bank_balance_base_units(inj_addr))
        bal_eth_m.set(_eth_rpc_get_balance_wei(eth_addr))

        # valset nonce metrics (chain-level repeated per orchestrator for label-join convenience)
        valset_nonce_latest_m.set(latest_valset_nonce)
        valset_nonce_observed_m.set(observed_valset_nonce)
        valset_nonce_diff_m.set(valset_diff)

        # Batch (still endpoint-based; if you want nonce-based later we can add it)
        try:
            r = requests.get(
                f"{CONFIG['inj_lcd']}/peggy/v1/batch/last?address={inj_addr}",
                timeout=CONFIG['request_timeout_s'],
            )
            r.raise_for_status()
            batch = r.json().get('batch')
            batch_pending_m.set(0 if batch is None else 1)
        except Exception as e:
            print(f"    Injective batch error: {e}")
            batch_pending_m.set(0)

        # Event nonce (chain-level)
        chain_nonce = _safe_int(lon, 0) if lon is not None else 0
        try:
            event_nonce_chain_m.set(chain_nonce)
        except Exception as e:
            print(f"    Injective event nonce chain set error: {e}")
            event_nonce_chain_m.set(0)

        # Event nonce + bonded handling
        try:
            r = requests.get(
                f"{CONFIG['inj_lcd']}/peggy/v1/oracle/event/{inj_addr}",
                timeout=CONFIG['request_timeout_s'],
            )
            if r.status_code >= 400:
                if _is_missing_previous_claim_bonded_error(r):
                    bonded_m.set(0)
                    event_nonce_orch_m.set(0)
                    event_nonce_diff_m.set(chain_nonce)
                    print("    Injective event nonce: missing previous claim -> bonded=0")
                else:
                    bonded_m.set(0)
                    event_nonce_orch_m.set(0)
                    event_nonce_diff_m.set(chain_nonce)
                    print(f"    Injective event nonce error: {r.status_code} {r.text}")
            else:
                j = r.json()
                orch_nonce = _safe_int(j['last_claim_event']['ethereum_event_nonce'], 0)
                event_nonce_orch_m.set(orch_nonce)
                event_nonce_diff_m.set(max(0, chain_nonce - orch_nonce))
                bonded_m.set(1)
        except Exception as e:
            print(f"    Injective event nonce exception: {e}")
            bonded_m.set(0)
            event_nonce_orch_m.set(0)
            event_nonce_diff_m.set(chain_nonce)

    print('Finished checking Injective Orchestrators.')


def main():
    if not CONFIG['orchestrators']:
        print("ERROR: No orchestrators configured. Set 'orchestrators' in config.yaml or CONFIG_PATH.")
        return

    print(f"Starting Injective Peggo Orchestrator Exporter on port {CONFIG['port']}...")
    start_http_server(CONFIG['port'])
    while True:
        try:
            print('Running checks...')
            check_injective_orchestrators()
            print('Checks completed. Sleeping...')
        except Exception as e:
            print(f"An error occurred in main loop: {e}")
        time.sleep(CONFIG['scrape_interval_s'])

if __name__ == "__main__":
    main()