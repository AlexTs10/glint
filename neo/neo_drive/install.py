"""Apply the three small integration points to a disposable pinned OSS checkout."""

import hashlib
import sys
from pathlib import Path

SOURCE_SHA = "59d9ba9bbb909cce89d20c661968d5ba1546acd20bfaf968faa8a76ffa304583"


def integrate(source):
    if hashlib.sha256(source.encode()).hexdigest() != SOURCE_SHA:
        raise ValueError("Expected unmodified Skydive-Neo aabcd1e live_server.py")
    source = source.replace(
        '        out_d = {\n            "n_chunks": target_c,',
        """        out_d = {
            "duplex_prob": way4_probs,
            "duplex_logits": dup_out["duplex_4way_logits"],
            "target_prob": F.softmax(dup_out["sd_logits"].float(), dim=-1)[:, 1],
            "gate_probs": gate_probs,
            "duplex_ctx": dup_out["duplex_ctx"],
            "n_chunks": target_c,""",
    )
    source = source.replace(
        "    harness = LiveHarness(",
        """    from neo_drive.native import DriveMixin
    class DriveHarness(DriveMixin, LiveHarness):
        pass
    harness = DriveHarness(""",
    )
    start = source.index("    srv = ThreadingHTTPServer(")
    end = source.index("    gpu_exec.serve_forever_on_main_thread()", start)
    source = (
        source[:start]
        + """    from neo_drive.web import serve
    serve(harness, gpu_exec, meta_info, args.host, args.port)
"""
        + source[end:]
    )
    for marker in ('"duplex_prob":', "class DriveHarness(", "from neo_drive.web import serve"):
        if source.count(marker) != 1:
            raise RuntimeError("Failed to integrate Neo")
    compile(source, "live_server.py", "exec")
    return source


if __name__ == "__main__":
    path = Path(sys.argv[1]) / "oss/server/live_server.py"
    path.write_text(integrate(path.read_text()))
