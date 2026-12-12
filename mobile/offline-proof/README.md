# Genesis Android: first offline repair proof

This is a Termux prototype for Genesis issue #1305, not an Android APK or a
background service. It runs one synthetic, ordinary Python arithmetic repair
on-device. Only the setup and downloads need internet. The proof sends data only
to a local model at `127.0.0.1`, never to GitHub or a hosted API.

## One-time setup (Android)

Use a 64-bit Android device with enough storage and memory for the local model.
In Termux, install Python. Build `llama-server` using the
[upstream Termux instructions](https://github.com/ggml-org/llama.cpp/blob/master/docs/android.md).
Use a CPU build. Download the
[IBM Granite 4.1 3B Q4_K_M GGUF](https://huggingface.co/ibm-granite/granite-4.1-3b-GGUF/tree/main).
The model alone is approximately 2.2 GB; runtime memory is additional.

## Run the proof

First, run the server in a Termux session. Replace the two paths with your local
binary and GGUF paths. Keep it bound to loopback:

```sh
/path/to/llama-server -m /path/to/granite-4.1-3b-Q4_K_M.gguf --host 127.0.0.1 --port 8080 -c 2048 -ngl 0
```

Then open a second Termux session in this directory and run:

```sh
python -m unittest discover -v
python gene_phone_proof.py --baseline
python gene_phone_proof.py --output run-1
```

Use a new output directory on every attempt. The proof starts with 593 failures
out of 852 cases. Success means zero failures after a model-generated repair.
It writes `receipt.json` with counts and elapsed time and a `candidate.diff` only on
success. The validation cases are the same before and after. The harness accepts
only a bounded arithmetic expression and interprets it; it does not run arbitrary
model-generated Python. It does not edit a repository, open a pull request,
train a model, or modify the installed Android app.

Phone speed, memory and battery behavior still need on-device measurement.

## Run from the Android app

With the local Termux model server already running, open the Android preview and
tap **Start Offline Repair Proof**. The app shows before/after counts directly
and saves its receipt privately. No Genesis API URL, bearer token, or GitHub
access is needed for this sample. Only the fixed loopback model endpoint uses
HTTP; remote Genesis endpoints remain HTTPS. The model is not bundled.
