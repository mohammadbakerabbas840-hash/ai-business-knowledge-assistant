"""Run in a disposable, credential-free AI image attached only to the scanner network."""
import os

import malware


def qualify():
    host = os.environ["CLAMD_HOST"]
    if not malware.screening_required() or malware.screening_contract()["signature_max_age"] != 86400:
        raise RuntimeError("Strict 24-hour signature policy required")
    before = malware.signature_snapshot(host)
    if not malware.current_signatures(before) or not malware.scanner_ready():
        raise RuntimeError("Scanner is not ready")
    if malware.scan_document(b"Synthetic scanner qualification.") != before[1]:
        raise RuntimeError("Clean probe was not verified")

    # Standard harmless antivirus test pattern, generated only in memory.
    sample = (b"X5O!P%@AP[4" + bytes([92]) + b"PZX54(P^)7CC)7}$EICAR-"
              b"STANDARD-ANTIVIRUS-TEST-FILE!$H+H*")
    try:
        malware.scan_document(sample)
    except malware.MalwareDetected:
        pass
    else:
        raise RuntimeError("Detection probe was not rejected")
    if malware.signature_snapshot(host) != before or not malware.scanner_ready():
        raise RuntimeError("Scanner changed during qualification")
    print(f"serial={before[0]} signed_at={before[1]} clean=verified detection=verified")


if __name__ == "__main__":
    qualify()
