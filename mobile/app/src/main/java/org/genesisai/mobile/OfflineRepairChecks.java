package org.genesisai.mobile;

/** Bounded arithmetic interpreter. The model's output is never executed as Java or Python. */
final class OfflineRepairChecks {
    static final String BASELINE = "minutes // block_size";
    static final int CASES = 852;

    static int failures(String text) {
        if (text == null || text.trim().isEmpty() || text.length() > 200) {
            throw new IllegalArgumentException("Invalid expression length");
        }
        Node expression = new Parser(text).parse();
        int failed = 0;
        int[][] examples = {{0,15,0},{1,15,1},{15,15,1},{16,15,2},{29,7,5}};
        for (int[] row : examples) {
            failed += wrong(expression, row[0], row[1], row[2]);
        }
        for (int minutes = 0; minutes <= 120; minutes++) {
            for (int block : new int[]{1,2,3,7,15,30,64}) {
                failed += wrong(expression, minutes, block,
                        minutes / block + (minutes % block == 0 ? 0 : 1));
            }
        }
        return failed;
    }

    private static int wrong(Node node, int minutes, int block, int expected) {
        try {
            return node.eval(minutes, block) == expected ? 0 : 1;
        } catch (ArithmeticException ignored) {
            return 1;
        }
    }

    private interface Node {
        long eval(long minutes, long block);
    }

    private static final class Parser {
        private final String text;
        private int pos;
        private int tokens;
        Parser(String text) { this.text = text; }

        Node parse() {
            Node node = sum();
            spaces();
            if (pos != text.length()) throw invalid();
            return node;
        }

        private Node sum() {
            Node left = product();
            for (;;) {
                if (take("+")) left = combine(left, product(), '+');
                else if (take("-")) left = combine(left, product(), '-');
                else return left;
            }
        }

        private Node product() {
            Node left = atom();
            for (;;) {
                if (take("//")) left = combine(left, atom(), '/');
                else if (take("%")) left = combine(left, atom(), '%');
                else if (take("*")) left = combine(left, atom(), '*');
                else return left;
            }
        }

        private Node atom() {
            if (take("(")) {
                Node node = sum();
                if (!take(")")) throw invalid();
                return node;
            }
            if (take("minutes")) return (m, b) -> m;
            if (take("block_size")) return (m, b) -> b;
            spaces();
            int start = pos;
            while (pos < text.length() && text.charAt(pos) >= '0' && text.charAt(pos) <= '9') pos++;
            if (pos == start || pos - start > 4 || (pos - start > 1 && text.charAt(start) == '0')) throw invalid();
            int value = Integer.parseInt(text.substring(start, pos));
            if (value > 1000) throw invalid();
            countToken();
            return (m, b) -> value;
        }

        private boolean take(String value) {
            spaces();
            if (!text.startsWith(value, pos)) return false;
            pos += value.length();
            countToken();
            return true;
        }

        private void countToken() {
            if (++tokens > 40) throw invalid();
        }

        private void spaces() {
            while (pos < text.length() && (text.charAt(pos) == ' ' || text.charAt(pos) == '\t')) pos++;
        }

        private IllegalArgumentException invalid() {
            return new IllegalArgumentException("Model did not return an allowed arithmetic expression");
        }

        private Node combine(Node a, Node b, char op) {
            return (m, size) -> {
                long x = a.eval(m, size), y = b.eval(m, size);
                long value;
                switch (op) {
                    case '+': value = Math.addExact(x, y); break;
                    case '-': value = Math.subtractExact(x, y); break;
                    case '*': value = Math.multiplyExact(x, y); break;
                    case '/': value = Math.floorDiv(x, y); break;
                    case '%': value = Math.floorMod(x, y); break;
                    default: throw new AssertionError(op);
                }
                if (value > 1_000_000_000_000L || value < -1_000_000_000_000L) {
                    throw new ArithmeticException("Arithmetic limit exceeded");
                }
                return value;
            };
        }
    }
}
