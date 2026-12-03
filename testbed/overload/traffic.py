"""Real TCP (DCTCP) traffic endpoints. Run inside a network namespace."""
import json, socket, struct, sys, threading, time, random

CC = b"dctcp"

def mk():
    s = socket.socket()
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_CONGESTION, CC)
    return s

def handle(c):
    try:
        c.settimeout(20)
        h = b""
        while len(h) < 8:
            d = c.recv(8 - len(h))
            if not d: return
            h += d
        n = struct.unpack("!Q", h)[0]
        while n > 0:
            d = c.recv(min(n, 65536))
            if not d: return
            n -= len(d)
        c.sendall(b"k")
    except OSError:
        pass
    finally:
        c.close()

def server(port):
    s = mk(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", port)); s.listen(1024)
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(c,), daemon=True).start()

BUF = b"x" * 65536

def flow(dst, port, size, tag, log, end):
    t0 = time.monotonic(); ok = False
    s = mk()
    try:
        s.settimeout(max(0.5, end - t0))
        s.connect((dst, port)); s.sendall(struct.pack("!Q", size))
        n = size
        while n > 0 and time.monotonic() < end:
            k = min(n, 16384); s.sendall(BUF[:k]); n -= k
        if n <= 0:
            s.settimeout(max(0.05, end - time.monotonic()))
            ok = s.recv(1) == b"k"
    except OSError:
        pass
    finally:
        if not ok:  # abort so nothing leaks into the next episode
            try: s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            except OSError: pass
        s.close()
    log.append([tag, t0, time.monotonic(), size, int(ok)])

class Live(list):
    def __init__(s, path): super().__init__(); s.f = open(path, "w", buffering=1); s.l = threading.Lock()
    def append(s, r):
        super().append(r)
        with s.l: s.f.write(json.dumps(r) + chr(10))

def client(spec):
    rng = random.Random(spec["seed"]); th = []
    log = Live(spec["out"] + ".live") if spec["kind"] == "rpc" else []
    start, end = spec["start"], spec["end"]; dst, port = spec["dst"], spec["port"]
    def go(size, tag):
        t = threading.Thread(target=flow, args=(dst, port, size, tag, log, end)); t.start(); th.append(t); return t
    def sleep_until(x):
        d = x - time.monotonic()
        if d > 0: time.sleep(d)
    def loop_worker(size, begin):
        sleep_until(begin)
        while time.monotonic() < end - 0.05:
            flow(dst, port, size, "bulk", log, end)
    k = spec["kind"]; sleep_until(start)
    if k == "rpc":
        t = start
        while t < end - 0.3:
            sleep_until(t); go(spec["size"], "rpc"); t += rng.expovariate(spec["rate"])
    elif k == "ai":
        t = start + rng.random() * spec["period"]; i = 0
        while t < end - 0.3:
            sleep_until(t)
            for _ in range(spec["flows"]): go(spec["size"], f"ai{i}")
            t += spec["period"]; i += 1
    elif k == "storage":
        for _ in range(spec["n"]):
            w = threading.Thread(target=loop_worker, args=(spec["size"], start + rng.random() * 0.3)); w.start(); th.append(w)
        for _ in range(spec.get("extra_n", 0)):
            w = threading.Thread(target=loop_worker, args=(spec["size"], spec["extra_at"] + rng.random() * 0.1)); w.start(); th.append(w)
    elif k == "shuffle":
        t = start
        while t < end - 0.3:
            sleep_until(t); go(spec["size"], "shf"); t += rng.expovariate(spec["rate"])
    for t in list(th): t.join()
    json.dump(log, open(spec["out"], "w"))

if __name__ == "__main__":
    if sys.argv[1] == "server": server(int(sys.argv[2]))
    else: client(json.loads(sys.argv[2]))
