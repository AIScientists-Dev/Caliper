"""Caliper CLI. `caliper init` chooses the confined working directory."""
from __future__ import annotations

import argparse
import json
import os

from .config import CONFIG_PATH, get_workspace, load_config, save_config


def cmd_init(args):
    default = get_workspace() or os.path.join(os.getcwd(), "caliper_workspace")
    path = args.path
    if not path:
        try:
            path = input(f"Caliper working directory [{default}]: ").strip()
        except EOFError:
            path = ""
    path = os.path.abspath(os.path.expanduser(path or default))
    os.makedirs(path, exist_ok=True)
    cfg = load_config()
    cfg["workspace"] = path
    save_config(cfg)
    print(f"\nWorkspace set to: {path}")
    print(f"Saved to:         {CONFIG_PATH}")
    print("All Caliper writes, temp files, and outputs are confined to this directory.")
    print("Input data elsewhere is read-only — Caliper reads it in place, never modifies it.")


def cmd_config(args):
    cfg = load_config()
    print(json.dumps(cfg, indent=2) if cfg else "(no config yet — run `caliper init`)")
    print(f"active workspace: {get_workspace() or '(none → defaults to ./caliper_workspace)'}")


def cmd_console(args):
    """Start the autopilot console on 127.0.0.1 (read-only over local agent transcripts)."""
    import time
    import webbrowser
    from .console.engine import Console
    from .console.server import run_in_thread

    world = None
    if args.demo:
        from .console.demo import DemoWorld, demo_connectors
        world = DemoWorld().build()
        console = Console(connectors=demo_connectors(world), dir_=world.data_dir)
    else:
        console = Console()
    console.start()
    if world:
        from .console.demo import mark_old_seen
        mark_old_seen(console)
    httpd, port = run_in_thread(console, port=args.port, demo=bool(args.demo))
    url = f"http://127.0.0.1:{port}/"
    s = console.scorer
    judge = s.status() if hasattr(s, "status") else {"name": getattr(s, "name", "?")}
    print(f"Caliper console: {url}" + ("   (demo data)" if args.demo else ""))
    print(f"  data dir: {console.dir}")
    print(f"  scorer:   {getattr(s, 'name', '?')}" +
          (f"  model={judge.get('model')} endpoint={'up' if judge.get('alive') else 'not answering -> heuristic'}"
           if "model" in judge else ""))
    print("  Ctrl-C to stop.")
    if not args.no_open:
        webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        console.stop()
        httpd.shutdown()
        if world:
            world.stop()


def cmd_doctor(args):
    """What this machine can run as Caliper's optional local judge, and whether it is up."""
    import os
    import urllib.request
    from .console.risk import detect_memory_gb, load_tiers, pick_model
    mem = detect_memory_gb()
    tiers = load_tiers()
    pick = pick_model(mem, tiers)
    url = (os.environ.get("CALIPER_JUDGE_URL") or "http://127.0.0.1:11434/v1").rstrip("/")
    models, up = [], False
    try:   # read-only probe; never starts a server
        with urllib.request.urlopen(url + "/models", timeout=1.5) as r:
            models = [m.get("id", "") for m in json.loads(r.read().decode()).get("data", [])]
            up = True
    except Exception:  # noqa: BLE001
        pass
    print(f"Memory:    {mem['ram_gb']} GB RAM" + (f", {mem['vram_gb']} GB GPU" if mem["vram_gb"] else ""))
    print(f"Tier:      {pick['name']}  ->  {pick['model']} ({pick.get('quant', '')}, ~{pick.get('download_gb', '?')} GB)")
    if pick.get("note"):
        print(f"           {pick['note']}")
    print(f"Endpoint:  {url}  " + ("answering" if up else "not answering (Caliper uses its rules; that is fine)"))
    if up:
        have = pick["model"] in models
        print(f"Model:     {'installed' if have else 'not installed on this endpoint'}")
    if not up or pick["model"] not in models:
        print(f"To add it: ollama pull {pick['model']}   (then: CALIPER_JUDGE_URL={url} caliper console)")
    print("\nTiers (by the larger of RAM and GPU memory):")
    for t in tiers:
        mark = "->" if t["name"] == pick["name"] else "  "
        lo = t.get("min_gb", 0)
        print(f" {mark} {t['name']:<9} {('>= ' + str(lo) + ' GB') if lo else 'any':<10} {t['model']:<24} "
              f"{t.get('quant', ''):<8} {t.get('examples', '')}" + ("  (manual)" if t.get("manual_only") else ""))
    print("\nQwen4 needs Ollama today: vLLM and Transformers do not load qwen4_moe yet (checked 2026-12-17).")
    print("Any OpenAI-compatible server works (vLLM, LM Studio, a DeepSeek cluster): set CALIPER_JUDGE_URL.")
    print("The console never calls a paid cloud API.")


def main(argv=None):
    p = argparse.ArgumentParser(prog="caliper",
                                description="Caliper: autopilot levels for AI agents, plus domain packs "
                                            "(ready-made analysis tools for a field, e.g. RNA-seq).")
    sub = p.add_subparsers(dest="cmd")
    pi = sub.add_parser("init", help="choose the confined working directory")
    pi.add_argument("path", nargs="?", help="working directory (prompted if omitted)")
    pi.set_defaults(func=cmd_init)
    pc = sub.add_parser("config", help="show current configuration")
    pc.set_defaults(func=cmd_config)
    pk = sub.add_parser("console", help="autopilot console for your AI agents (local web UI)")
    pk.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: first free from 8765)")
    pk.add_argument("--demo", action="store_true", help="replay synthetic sessions instead of your own")
    pk.add_argument("--no-open", action="store_true", help="do not open a browser")
    pk.set_defaults(func=cmd_console)
    pd = sub.add_parser("doctor", help="what local judge model this machine can run, and is it up")
    pd.set_defaults(func=cmd_doctor)
    from .packs.install import add_parser as add_pack
    add_pack(sub)
    from .bench.cli import add_parser as add_bench
    add_bench(sub)
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return
    return args.func(args)


if __name__ == "__main__":
    main()
