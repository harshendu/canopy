import { useQuery } from "@tanstack/react-query";

import { api, ApiError } from "../api/client";
import type { LearningSuiteLink } from "../api/types";
import { isConnected } from "./devProfile";
import { featureOn, useFeatures } from "./useFeatures";

export const LEARNING_SUITE_KEY = ["learning-suite"] as const;

/**
 * The learning-suite link (GET /integrations/learning-suite): whether canopy works with the
 * suite (connected) or alone. Gated by `integrations.learning_suite`; a 403 reads as
 * standalone. The SSE `learning_suite` and `features` events refresh it live.
 */
export function useLearningSuite(): {
  link: LearningSuiteLink | null;
  connected: boolean;
  gateOn: boolean;
  loading: boolean;
} {
  const features = useFeatures();
  const gateOn = featureOn(features, "integrations.learning_suite");
  const query = useQuery({
    queryKey: LEARNING_SUITE_KEY,
    queryFn: async () => {
      try {
        return await api.get<LearningSuiteLink>("/integrations/learning-suite");
      } catch (error) {
        if (error instanceof ApiError && error.status === 403) return null;
        throw error;
      }
    },
    enabled: gateOn,
    staleTime: 60 * 1000,
  });
  const link = gateOn ? (query.data ?? null) : null;
  return { link, connected: isConnected(link), gateOn, loading: gateOn && query.isLoading };
}
