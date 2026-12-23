import { Card, CardContent, CardHeader, CardTitle} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useTranslation } from "react-i18next";
import { colors, radius, space } from "../tokens";
import type { SupplierRiskItem } from "../types/dashboard";
import Skeleton from "./Skeleton";

interface SupplierRiskProps {
  supplierRisk: SupplierRiskItem[];
  loading: boolean;
  error: boolean;
  onRetry: () => void;
}

function SupplierRisk({
  supplierRisk,
  loading,
  error,
  onRetry,
}: SupplierRiskProps) {
  const { t } = useTranslation();

  if (loading) {
    return (
      <div
        style={{
          background: colors.surface,
          borderRadius: radius.lg,
          padding: space.lg,
        }}
      >
        <Skeleton width="30%" height={24} />

        <div style={{ marginTop: space.md }}>
          <Skeleton width="100%" height={250} />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div
        role="alert"
        style={{
          background: colors.surface,
          borderRadius: radius.lg,
          padding: space.lg,
          color: colors.danger,
        }}
      >
        <div>{t("supplierRisk.error")}</div>

        <Button
          type="button"
          variant="outline"
          onClick={onRetry}
          style={{ marginTop: space.md }}
        >
          {t("common.retry")}
        </Button>
      </div>
    );
  }

  if (supplierRisk.length === 0) {
    return (
      <div
        role="status"
        style={{
          background: colors.surface,
          borderRadius: radius.lg,
          padding: space.lg,
          color: colors.textMuted,
        }}
      >
        {t("supplierRisk.empty")}
      </div>
    );
  }

  const getRiskColor = (riskScore: number) => {
    if (riskScore >= 0.7) {
      return colors.danger;
    }

    if (riskScore >= 0.4) {
      return colors.warning;
    }

    return colors.success;
  };

  const getRiskLevel = (riskScore: number) => {
    if (riskScore >= 0.7) {
      return t("supplierRisk.high");
    }

    if (riskScore >= 0.4) {
      return t("supplierRisk.medium");
    }

    return t("supplierRisk.low");
  };

  return (
    <Card className="w-full">
      <CardHeader>
        <CardTitle>{t("supplierRisk.title")}</CardTitle>

        <p className="text-sm text-muted-foreground">
          {t("supplierRisk.description")}
        </p>
      </CardHeader>

      <CardContent>
        <div
          style={{
            display: "grid",
            gap: space.sm,
          }}
        >
          {supplierRisk.map((supplier) => {
            const riskColor = getRiskColor(supplier.risk_score);
            const riskLevel = getRiskLevel(supplier.risk_score);

            return (
              <div
                key={supplier.supplier}
                style={{
                  border: `1px solid ${colors.border}`,
                  borderRadius: radius.md,
                  padding: space.md,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    gap: space.sm,
                    marginBottom: space.md,
                    flexWrap: "wrap",
                  }}
                >
                  <div
                    style={{
                      color: colors.textMuted,
                      fontWeight: 700,
                      overflowWrap: "anywhere",
                    }}
                  >
                    {supplier.supplier}
                  </div>

                  <div
                    style={{
                      color: riskColor,
                      fontSize: 13,
                      fontWeight: 600,
                    }}
                  >
                    {t("supplierRisk.riskLevel", { level: riskLevel })}
                  </div>
                </div>

                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(2, minmax(0, 1fr))",
                    gap: space.md,
                  }}
                >
                  <div>
                    <div
                      style={{
                        color: colors.textMuted,
                        fontSize: 12,
                      }}
                    >
                      {t("supplierRisk.riskScore")}
                    </div>

                    <div
                      style={{
                        color: riskColor,
                        fontWeight: 600,
                        marginTop: space.xs,
                      }}
                    >
                      {(supplier.risk_score * 100).toFixed(0)}%
                    </div>
                  </div>

                  <div>
                    <div
                      style={{
                        color: colors.textMuted,
                        fontSize: 12,
                      }}
                    >
                      {t("supplierRisk.confidence")}
                    </div>

                    <div
                      style={{
                        color: colors.textMuted,
                        fontWeight: 700,
                        marginTop: space.xs,
                      }}
                    >
                      {(supplier.confidence * 100).toFixed(0)}%
                    </div>
                  </div>
                </div>

                <div style={{ marginTop: space.md }}>
                  <div
                    style={{
                      color: colors.textMuted,
                      fontSize: 12,
                      marginBottom: space.xs,
                    }}
                  >
                    {t("supplierRisk.sentiment")}
                  </div>

                  <div
                    style={{
                      display: "flex",
                      flexWrap: "wrap",
                      gap: space.md,
                      fontSize: 12,
                    }}
                  >
                    <span style={{ color: colors.success }}>
                      {t("supplierRisk.positive")}{" "}
                      {(supplier.sentiment_breakdown.positive * 100).toFixed(
                        0,
                      )}
                      %
                    </span>

                    <span style={{ color: colors.danger }}>
                      {t("supplierRisk.negative")}{" "}
                      {(supplier.sentiment_breakdown.negative * 100).toFixed(
                        0,
                      )}
                      %
                    </span>

                    <span style={{ color: colors.textMuted }}>
                      {t("supplierRisk.neutral")}{" "}
                      {(supplier.sentiment_breakdown.neutral * 100).toFixed(0)}
                      %
                    </span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
}

export default SupplierRisk;
