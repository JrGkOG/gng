# Positioning and references (D07)

## The idea in one line

Observed failure → bounded reproducer → tested settings → CI.

A graceful Kubernetes rollout can still drop requests if the pod stops before load balancers stop sending it traffic. Dr Doom reproduces that drop on a local cluster, lets Flagsmith pick the shutdown strategy at preStop time for each simulated workload, measures which strategy keeps requests alive, and turns the recorded failure into a regression test that CI replays.

## Prior art we build on

- **Chaos Mesh** and **LitmusChaos** inject pod faults and deletions. Dr Doom does not inject faults; it compares shutdown strategies under a normal rollout and keeps the failure as a test.
- **kube-score** statically flags missing preStop hooks and probes. Dr Doom measures what actually happens at runtime.
- **Delta debugging** (Zeller and Hildebrandt) is the basis for shrinking a failing run into a smaller reproducer. Our reduction is bounded, so the result may not be minimal.

## References

All links checked on 26 Nov 2026.

1. Kubernetes, Pod lifecycle: termination of Pods. <https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/>
2. Kubernetes, Explore termination behavior for Pods and their endpoints. <https://kubernetes.io/docs/tutorials/services/pods-and-endpoint-termination-flow/>
3. Kubernetes issue #105703, "Pod looses network connection (connection refused errors) during graceful shutdown period" (historical report). <https://github.com/kubernetes/kubernetes/issues/105703>
4. kind: Kubernetes in Docker. <https://kind.sigs.k8s.io/>
5. Flagsmith Python SDK. <https://github.com/Flagsmith/flagsmith-python-client>
6. Flagsmith docs, Run an experiment. <https://docs.flagsmith.com/experimentation/run-an-experiment>
7. Flagsmith docs, Analyse an experiment. <https://docs.flagsmith.com/experimentation/analyse-an-experiment>
8. Chaos Mesh, Simulate pod faults. <https://chaos-mesh.org/docs/simulate-pod-chaos-on-kubernetes/>
9. LitmusChaos, pod-delete experiment. <https://litmuschaos.github.io/litmus/experiments/categories/pods/pod-delete/>
10. kube-score. <https://github.com/zegl/kube-score>
11. A. Zeller and R. Hildebrandt, "Simplifying and Isolating Failure-Inducing Input", IEEE Transactions on Software Engineering 28(2), 2002. <https://doi.org/10.1109/32.988498>

Flagsmith Experimentation is in beta. SDK calls are verified against the pinned `flagsmith==6.7.0`.
