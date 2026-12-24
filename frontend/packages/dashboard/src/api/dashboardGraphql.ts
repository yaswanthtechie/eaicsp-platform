import { useEffect, useMemo } from "react";
import { useQuery } from "@apollo/client/react";
import { GET_DASHBOARD } from "../graphql/queries";
import { zDashboardQueryData } from "../graphql/types";

export function useDashboardData() {
  const result = useQuery<unknown>(GET_DASHBOARD);

  // Preserve the last available Apollo result during a refetch.
  const candidate = result.data ?? result.previousData;

  const validation = useMemo(() => {
    if (candidate === undefined) {
      return undefined;
    }

    return zDashboardQueryData.safeParse(candidate);
  }, [candidate]);

  const validationError = useMemo(() => {
    if (!validation || validation.success) {
      return undefined;
    }

    return new Error("Dashboard GraphQL response failed validation.");
  }, [validation]);

  useEffect(() => {
    if (validation && !validation.success) {
      console.warn(
        "Dashboard GraphQL response failed validation:",
        validation.error.issues.map((issue) => ({
          path: issue.path.join("."),
          message: issue.message,
          code: issue.code,
        })),
      );
    }
  }, [validation]);

  // If a refetch fails, Apollo clears `data` but keeps `previousData`.
  // Keep showing the last good data so a failed refresh never blanks
  // a dashboard the user is already looking at.
  return {
    ...result,
    data: validation?.success ? validation.data : undefined,
    error: validationError ?? result.error,

  };
}