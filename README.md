# LLM-Driven Automated Structural Analysis Prototype (OpenSeesPy / FEM)

An end-to-end research prototype exploring natural-language-driven structural engineering workflows, combining structured parameter extraction, automated finite element analysis, and physics-informed analytical verification.

## Benchmark Evaluation (10 Structural Cases)
- Analysis Execution Rate: 10 / 10 (100.0%)
- Physics Verification Pass Rate (<1% error): 10 / 10 (100.0%)
- Mean Relative Error vs. Analytical Ground Truth: 0.0000%

![Benchmark Demo Output](demo_output.png)

## Quick Start
pip install -r requirements.txt
python benchmark.py --mock
