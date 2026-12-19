from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "mobile/app/src/main/java/org/genesisai/mobile"


def test_android_button_and_loopback_policy():
    manifest = ET.parse(ROOT / "mobile/app/src/main/AndroidManifest.xml")
    ns = "{http://schemas.android.com/apk/res/android}"
    app = manifest.find("application")
    assert app.get(ns + "networkSecurityConfig") == "@xml/genesis_network_policy"
    policy = ET.parse(ROOT / "mobile/app/src/main/res/xml/genesis_network_policy.xml").getroot()
    assert policy.find("base-config").get("cleartextTrafficPermitted") == "false"
    assert [(d.text, d.get("includeSubdomains")) for d in policy.findall(".//domain")] == [
        ("127.0.0.1", "false")
    ]
    assert "Start Offline Repair Proof" in (SRC / "MainActivity.java").read_text()
    runner = (SRC / "OfflineRepairProof.java").read_text()
    assert "http://127.0.0.1:8080/v1/chat/completions" in runner
    assert "Proxy.NO_PROXY" in runner
    assert "setInstanceFollowRedirects(false)" in runner
    assert '"Authorization"' not in runner


@pytest.mark.skipif(not shutil.which("javac") or not shutil.which("java"), reason="requires a JDK")
def test_android_interpreter_has_the_same_before_and_after(tmp_path):
    probe = tmp_path / "Probe.java"
    probe.write_text("""package org.genesisai.mobile;
public final class Probe {
    public static void main(String[] args) {
        if (OfflineRepairChecks.CASES != 852
            || OfflineRepairChecks.failures("minutes // block_size") != 593
            || OfflineRepairChecks.failures("(minutes + block_size - 1) // block_size") != 0
            || OfflineRepairChecks.failures("minutes // (block_size - block_size)") != 852)
            throw new AssertionError("Unexpected proof counts");
        for (String invalid : new String[]{"print(minutes)", "minutes ** 2", "30 / 4", "x", "1.5", "01"}) {
            try {
                OfflineRepairChecks.failures(invalid);
                throw new AssertionError("Accepted disallowed syntax");
            } catch (IllegalArgumentException expected) {}
        }
    }
}
""", encoding="utf-8")
    subprocess.run(["javac", "-d", str(tmp_path), str(SRC / "OfflineRepairChecks.java"), str(probe)],
                   check=True, timeout=30, capture_output=True, text=True)
    subprocess.run(["java", "-cp", str(tmp_path), "org.genesisai.mobile.Probe"],
                   check=True, timeout=10, capture_output=True, text=True)
