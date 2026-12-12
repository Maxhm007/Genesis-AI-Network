package org.genesisai.mobile;

import org.json.JSONArray;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;

final class OfflineRepairProof {
    private static final String ENDPOINT = "http://127.0.0.1:8080/v1/chat/completions";
    private static final String PROMPT = "Repair only the return expression in this Python function:\n"
            + "def blocks_needed(minutes, block_size):\n    return minutes // block_size\n"
            + "Inputs are nonnegative minutes and positive block_size, both integers. Return blocks "
            + "needed to cover every minute: zero for zero, exact for multiples, one extra for a partial block. "
            + "Reply with exactly one JSON object: {\"expression\":\"<new expression>\"}. "
            + "Use only minutes, block_size, integer constants, parentheses, +, -, *, //, or %. No calls or commentary.";

    static JSONObject run() throws Exception {
        int before = OfflineRepairChecks.failures(OfflineRepairChecks.BASELINE);
        if (before == 0) throw new IllegalStateException("Baseline unexpectedly passed");
        long start = System.nanoTime();
        JSONObject response = askModel();
        String raw = response.getJSONArray("choices").getJSONObject(0).getJSONObject("message").getString("content");
        JSONObject answer = new JSONObject(raw);
        Object value = answer.get("expression");
        if (answer.length() != 1 || !(value instanceof String)) {
            throw new IOException("Local model did not return one expression");
        }
        String expression = (String) value;
        int after = OfflineRepairChecks.failures(expression);
        JSONObject receipt = new JSONObject().put("cases", OfflineRepairChecks.CASES)
                .put("before_failed", before).put("after_failed", after)
                .put("elapsed_ms", (System.nanoTime() - start) / 1_000_000L)
                .put("model", response.optString("model", "not reported"));
        if (after == 0) receipt.put("candidate", "return " + expression.trim());
        return receipt;
    }

    private static JSONObject askModel() throws Exception {
        JSONObject request = new JSONObject()
                .put("messages", new JSONArray().put(new JSONObject().put("role", "user").put("content", PROMPT)))
                .put("temperature", 0).put("max_tokens", 96).put("stream", false)
                .put("response_format", new JSONObject().put("type", "json_object"));
        byte[] body = request.toString().getBytes(StandardCharsets.UTF_8);
        HttpURLConnection connection = (HttpURLConnection) new URL(ENDPOINT).openConnection(Proxy.NO_PROXY);
        try {
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(3000);
            connection.setReadTimeout(120000);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            connection.setFixedLengthStreamingMode(body.length);
            try (OutputStream out = connection.getOutputStream()) { out.write(body); }
            if (connection.getResponseCode() != 200) throw new IOException("Local model returned an error");
            try (InputStream in = connection.getInputStream(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[2048];
                for (int n; (n = in.read(buffer)) != -1; ) {
                    if (out.size() + n > 131072) throw new IOException("Local model response exceeded limit");
                    out.write(buffer, 0, n);
                }
                return new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
            }
        } finally {
            connection.disconnect();
        }
    }
}
