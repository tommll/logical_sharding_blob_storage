#!/bin/bash
# Quick load testing script

set -e

echo "🔥 Logical Sharding Layer - Load Test Runner"
echo "=============================================="
echo ""

# Check if gateway is running
if ! curl -s http://localhost:8000/health > /dev/null 2>&1; then
    echo "❌ Gateway is not running!"
    echo "   Start it with: docker-compose up -d"
    exit 1
fi

echo "✅ Gateway is running"
echo ""

# Create results directory
mkdir -p results
TIMESTAMP=$(date +%Y%m%d-%H%M%S)

# Parse arguments
SCENARIO=${1:-quick-test}

case $SCENARIO in
    quick|quick-test)
        echo "🎯 Running quick test (100 requests)..."
        python3 -m simulations.cli \
            --scenario quick-test \
            --output "results/quick-test-${TIMESTAMP}.json"
        ;;

    read|read-heavy)
        echo "🎯 Running read-heavy workload..."
        python3 -m simulations.cli \
            --scenario read-heavy \
            --output "results/read-heavy-${TIMESTAMP}.json"
        ;;

    write|write-heavy)
        echo "🎯 Running write-heavy workload..."
        python3 -m simulations.cli \
            --scenario write-heavy \
            --output "results/write-heavy-${TIMESTAMP}.json"
        ;;

    metadata)
        echo "🎯 Running metadata-intensive test..."
        python3 -m simulations.cli \
            --scenario metadata-intensive \
            --output "results/metadata-${TIMESTAMP}.json"
        ;;

    stress)
        echo "🎯 Running stress test (5 minutes)..."
        python3 -m simulations.cli \
            --scenario stress-test \
            --output "results/stress-${TIMESTAMP}.json"
        ;;

    spike)
        echo "🎯 Running spike test..."
        python3 -m simulations.cli \
            --scenario spike-test \
            --output "results/spike-${TIMESTAMP}.json"
        ;;

    ramp)
        echo "🎯 Running ramp test (capacity finding)..."
        python3 -m simulations.cli \
            --scenario ramp-test \
            --output "results/ramp-${TIMESTAMP}.json"
        ;;

    realistic|mix)
        echo "🎯 Running realistic mixed workload (10 minutes)..."
        python3 -m simulations.cli \
            --scenario realistic-mix \
            --output "results/realistic-${TIMESTAMP}.json"
        ;;

    all)
        echo "🎯 Running all scenarios..."
        echo ""

        for test in quick-test read-heavy metadata-intensive stress-test; do
            echo "📊 Running: $test"
            python3 -m simulations.cli \
                --scenario $test \
                --output "results/${test}-${TIMESTAMP}.json"
            echo ""
        done

        echo "✅ All tests completed!"
        echo "   Results saved in: results/"
        exit 0
        ;;

    custom)
        shift
        echo "🎯 Running custom test with args: $@"
        python3 -m simulations.cli "$@" --output "results/custom-${TIMESTAMP}.json"
        ;;

    list)
        python3 -m simulations.cli --list-scenarios
        exit 0
        ;;

    *)
        echo "❌ Unknown scenario: $SCENARIO"
        echo ""
        echo "Usage: $0 [scenario]"
        echo ""
        echo "Available scenarios:"
        echo "  quick        - Quick validation test (100 requests)"
        echo "  read-heavy   - Read-dominated workload"
        echo "  write-heavy  - Write-dominated workload"
        echo "  metadata     - HEAD/LIST intensive"
        echo "  stress       - High load stress test"
        echo "  spike        - Sudden traffic spikes"
        echo "  ramp         - Gradual load increase"
        echo "  realistic    - Production-like mixed workload"
        echo "  all          - Run all scenarios"
        echo "  custom       - Custom test (pass args after 'custom')"
        echo "  list         - List all scenarios with details"
        echo ""
        echo "Examples:"
        echo "  $0 quick"
        echo "  $0 stress"
        echo "  $0 custom --requests 1000 --rps 100"
        exit 1
        ;;
esac

# Find the output file
RESULT_FILE=$(ls -t results/*-${TIMESTAMP}.json 2>/dev/null | head -1)

if [ -n "$RESULT_FILE" ]; then
    echo ""
    echo "📊 Visualizing results..."
    echo ""
    python3 -m simulations.visualize "$RESULT_FILE"

    echo ""
    echo "💾 Results saved to: $RESULT_FILE"
    echo ""
    echo "To visualize again:"
    echo "  python3 -m simulations.visualize $RESULT_FILE"
    echo ""
    echo "To compare with another run:"
    echo "  python3 -m simulations.visualize $RESULT_FILE --compare results/other.json"
fi

echo ""
echo "🎉 Done!"
