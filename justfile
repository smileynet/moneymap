# moneymap justfile -- task runner for development and serving

# Default recipe: show available commands
default:
    @just --list

# Install moneymap in development mode with all extras
install:
    pip install -e ".[dev]"

# Run full pipeline on sample data
sample:
    moneymap run --sample

# Run full pipeline on user data (reads ./moneymap.yaml)
run:
    moneymap run

# Run tests
test:
    pytest tests/ -v

# Lint: verify all modules compile
lint:
    python3 -m py_compile moneymap/*.py

# Clean generated output
clean:
    rm -rf output/
    find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

# Generate sample output and serve the dashboard on the local network.
# Opens the interactive HTML dashboard at http://<local-ip>:8000
# Accessible from any device on the same network (phone, tablet, laptop).
serve port="8000": sample
    #!/usr/bin/env bash
    set -euo pipefail
    local_ip=$(hostname -I | tr ' ' '\n' | grep '^192\.168\.' | head -1)
    if [ -z "$local_ip" ]; then
        local_ip="0.0.0.0"
        echo "No 192.168.x.x address found. Binding to all interfaces."
    fi
    echo ""
    echo "  Dashboard: http://${local_ip}:{{port}}/budget_dashboard.html"
    echo "  Reports:   http://${local_ip}:{{port}}/reports/"
    echo "  Charts:    http://${local_ip}:{{port}}/charts/"
    echo ""
    echo "  Open the dashboard URL on any device on your network."
    echo "  Press Ctrl+C to stop."
    echo ""
    cd output && python3 -m http.server {{port}} --bind "$local_ip"

# Serve an existing output directory (skip regeneration)
serve-only port="8000":
    #!/usr/bin/env bash
    set -euo pipefail
    if [ ! -f output/budget_dashboard.html ]; then
        echo "No dashboard found. Run 'just sample' or 'just run' first."
        exit 1
    fi
    local_ip=$(hostname -I | tr ' ' '\n' | grep '^192\.168\.' | head -1)
    if [ -z "$local_ip" ]; then
        local_ip="0.0.0.0"
    fi
    echo ""
    echo "  Dashboard: http://${local_ip}:{{port}}/budget_dashboard.html"
    echo "  Reports:   http://${local_ip}:{{port}}/reports/"
    echo "  Charts:    http://${local_ip}:{{port}}/charts/"
    echo ""
    cd output && python3 -m http.server {{port}} --bind "$local_ip"

# Serve a specific moneymap.yaml config's output on the local network
serve-config config port="8000":
    #!/usr/bin/env bash
    set -euo pipefail
    moneymap run --config "{{config}}" --output output
    local_ip=$(hostname -I | tr ' ' '\n' | grep '^192\.168\.' | head -1)
    if [ -z "$local_ip" ]; then
        local_ip="0.0.0.0"
    fi
    echo ""
    echo "  Dashboard: http://${local_ip}:{{port}}/budget_dashboard.html"
    echo ""
    cd output && python3 -m http.server {{port}} --bind "$local_ip"
