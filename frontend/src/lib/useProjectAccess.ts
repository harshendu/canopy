import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { ProjectAccess } from "../api/types";

/**
 * What the signed-in person may do on a project (USER_FLOWS §R6), as the server says it.
 * `mayPlan`: its plan, whatever their role. `mayGovern`: also what controls its work and what a
 * planner's role alone opens (risks, outcomes, sprints, tracker links). Both false while it
 * loads or when it failed, so no control shows that the server would refuse.
 */
export function useProjectAccess(projectId: number | null) {
  const query = useQuery({
    queryKey: ["project-access", projectId],
    queryFn: () => api.get<ProjectAccess>(`/projects/${projectId}/access`),
    enabled: projectId !== null,
  });
  return {
    query,
    access: query.data,
    mayPlan: query.data?.can_edit ?? false,
    mayGovern: query.data?.can_govern ?? false,
  };
}
