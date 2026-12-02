"""
Terminal chat for testing:   python -m app.chat            (auto-routes departments)
                              python -m app.chat -d HR      (force a department)
Commands inside the chat:  /dept HR | /dept all | /reset | /sources | /quit
"""
import argparse
import sys

from app.logging_config import setup_logging


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", "-v", action="store_true", help="show retrieval logs")
    
    args = ap.parse_args()

    setup_logging(console_level="INFO" if args.verbose else "WARNING")
    from app.rag.chain import RAGService

    rag = RAGService()
    dept, history, last_sources = args.department, [], []
    print("Company assistant ready. Type /quit to exit, /dept HR to fix a department, /sources to see sources.\n")

    while True:
        try:
            q = input(f"[{dept or 'auto'}] You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not q:
            continue
        if q in ("/quit", "/exit"):
            break
        if q.startswith("/dept"):
            val = q.split(maxsplit=1)[1] if " " in q else "all"
            dept = None if val.lower() == "all" else val
            print(f"  department -> {dept or 'auto'}")
            continue
        if q == "/reset":
            history.clear()
            print("  history cleared")
            continue
        if q == "/sources":
            for s in last_sources:
                loc = f"p{s['page']}" if s.get("page") else (f"rows {s['rows']}" if s.get("rows") else "")
                star = "*" if s["cited"] else " "
                print(f"  {star}[{s['ref']}] {s['department']}/{s['file_name']} {loc} "
                      f"{s.get('section') or ''} (dist={s['distance']})")
            continue

        print("Assistant: ", end="", flush=True)
        answer = []
        try:
            for ev in rag.stream(q, department=dept, history=history):
                if ev["type"] == "meta" and ev["department"]:
                    print(f"({ev['department']}) ", end="", flush=True)
                elif ev["type"] == "token":
                    answer.append(ev["content"])
                    print(ev["content"], end="", flush=True)
                elif ev["type"] == "done":
                    last_sources = ev["sources"]
                    cited = [s for s in last_sources if s["cited"]] or last_sources[:3]
                    refs = ", ".join(f"[{s['ref']}] {s['file_name']}"
                                     + (f" p{s['page']}" if s.get("page") else "") for s in cited)
                    print(f"\n  Sources: {refs or '-'}   ({ev['timings']})\n")
        except Exception as e:
            print(f"\n  ERROR: {e}\n")
            continue
        history += [{"role": "user", "content": q}, {"role": "assistant", "content": "".join(answer)}]
    return 0


if __name__ == "__main__":
    sys.exit(main())