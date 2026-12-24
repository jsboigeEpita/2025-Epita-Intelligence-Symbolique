from types import SimpleNamespace

import pytest

from argumentation_analysis.services import benchmark_service as bs
from argumentation_analysis.services.benchmark_service import BenchmarkService

# Durée simulée de la fonction factice (en secondes)
CALL_DURATION = 0.1


def test_measure_latency_records_correct_time(monkeypatch):
    """
    Vérifie que BenchmarkService.measure_latency mesure et enregistre
    correctement le temps d'exécution d'une fonction.

    L'horloge simulée remplace le nom ``time`` du module testé, jamais les
    fonctions du module ``time`` : un fil laissé par un autre test les lirait.
    """
    ticks = iter([1000.0, 1000.0 + CALL_DURATION])
    calls = []

    def dummy_function():
        calls.append("called")
        return "done"

    monkeypatch.setattr(
        bs,
        "time",
        SimpleNamespace(perf_counter=lambda: next(ticks), time=lambda: 0.0),
    )

    # 1. Arrange
    benchmark_service = BenchmarkService()

    # 2. Act
    result, latency = benchmark_service.measure_latency(dummy_function)

    # 3. Assert
    assert result == "done"
    assert calls == ["called"]
    # Vérifie que la latence calculée correspond exactement à la durée simulée
    assert latency == pytest.approx(CALL_DURATION)


def test_record_metrics():
    """
    Vérifie que le BenchmarkService enregistre correctement différentes métriques.
    """
    # 1. Arrange
    benchmark_service = BenchmarkService()
    function_name = "test_function"

    # 2. Act
    benchmark_service.record_metric(
        function_name, success=True, value=0.123, metric_type="latency"
    )
    benchmark_service.record_metric(
        function_name, success=True, value=0.125, metric_type="latency"
    )
    benchmark_service.record_metric(
        function_name, success=False, value=1, metric_type="error_count"
    )

    # 3. Assert
    assert function_name in benchmark_service.metrics
    metrics_list = benchmark_service.metrics[function_name]

    assert len(metrics_list) == 3

    # Vérification de la première métrique de latence
    assert metrics_list[0]["success"] is True
    assert metrics_list[0]["value"] == 0.123
    assert metrics_list[0]["metric_type"] == "latency"

    # Vérification de la deuxième métrique de latence
    assert metrics_list[1]["success"] is True
    assert metrics_list[1]["value"] == 0.125
    assert metrics_list[1]["metric_type"] == "latency"

    # Vérification de la métrique d'erreur
    assert metrics_list[2]["success"] is False
    assert metrics_list[2]["value"] == 1
    assert metrics_list[2]["metric_type"] == "error_count"
