import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { colors, radius, space } from "../tokens";
import Skeleton from "./Skeleton";
import { visuallyHidden } from "./visuallyHidden";

interface SupplierRiskDistributionProps {
  supplierRisk: { risk_score: number }[];
  loading: boolean;
  error: boolean;
  onRetry: () => void;
}
function SupplierRiskDistribution({
  supplierRisk,
  loading,
  error,
  onRetry,
}: SupplierRiskDistributionProps) {
  const { t } = useTranslation();

  const distribution = useMemo(() => {
    const result = {
      Low: 0,
      Medium: 0,
      High: 0,
    };

    supplierRisk.forEach((supplier) => {
      if (supplier.risk_score < 0.4) {
        result.Low += 1;
      } else if (supplier.risk_score < 0.7) {
        result.Medium += 1;
      } else {
        result.High += 1;
      }
    });

    return [
      { risk: t("supplierRiskDistribution.low"), count: result.Low },
      { risk: t("supplierRiskDistribution.medium"), count: result.Medium },
      { risk: t("supplierRiskDistribution.high"), count: result.High },
    ];
  }, [supplierRisk, t]);

  if (loading) {
    return (
      <div
        role="status"
        aria-busy="true"
        aria-label={t("supplierRiskDistribution.loading")}
        style={{
          background: colors.surface,
          borderRadius: radius.md,
          padding: space.lg,
        }}
      >
        <Skeleton width="35%" height={24} />

        <div style={{ marginTop: space.md }}>
          <Skeleton width="100%" height={280} />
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
          borderRadius: radius.md,
          padding: space.lg,
          color: colors.danger,
        }}
      >
        <div>{t("supplierRiskDistribution.error")}</div>

        <Button
          type="button"
          variant="outline"
          size="lg"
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
          borderRadius: radius.md,
          padding: space.lg,
          color: colors.textMuted,
        }}
      >
        {t("supplierRiskDistribution.empty")}
      </div>
    );
  }

  return (
    <Card className="w-full">
      <CardHeader>
        <CardTitle>{t("supplierRiskDistribution.title")}</CardTitle>

        <p className="text-sm text-muted-foreground">
          {t("supplierRiskDistribution.description")}
        </p>
      </CardHeader>

      <CardContent>
        <div
          role="img"
          aria-label={t("supplierRiskDistribution.chartLabel")}
          style={{ width: "100%", height: 280 }}
        >
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={distribution}>
              <CartesianGrid strokeDasharray="3 3" />

              <XAxis dataKey="risk" />

              <YAxis allowDecimals={false} />

              <Tooltip />

              <Bar
                dataKey="count"
                name={t("supplierRiskDistribution.suppliers")}
                fill={colors.primary}
                radius={[6, 6, 0, 0]}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>

        <table style={visuallyHidden}>
          <caption>{t("supplierRiskDistribution.tableCaption")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("supplierRiskDistribution.riskLevel")}</th>
              <th scope="col">{t("supplierRiskDistribution.supplierCount")}</th>
            </tr>
          </thead>
          <tbody>
            {distribution.map((item) => (
              <tr key={item.risk}>
                <td>{item.risk}</td>
                <td>{item.count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

export default SupplierRiskDistribution;
