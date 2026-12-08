import { useEffect, useState } from "react";
import type { BenchmarkResult } from "../types";

export function useBenchmark() {
  const [result, setResult] = useState<BenchmarkResult | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    fetch("/api/benchmarks/latest")
      .then(async (response) => {
        if (!response.ok) throw new Error(response.status === 404 ? "Run the benchmark to populate results." : "Could not load benchmark.");
        return (await response.json()) as BenchmarkResult;
      })
      .then(setResult)
      .catch((reason: Error) => setError(reason.message));
  }, []);
  return { result, error };
}
