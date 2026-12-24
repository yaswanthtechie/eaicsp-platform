import { useTranslation } from "react-i18next";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { colors, radius, space } from "../tokens";
import Skeleton from "./Skeleton";
import { formatNumber, formatPercentage } from "../utils/formatting";

interface ShipmentStatusProps {
  shipmentStatus?: {
    total: number;
    pending: number;
    delivered: number;
    in_transit: number;
    delayed: number;
    cancelled: number;
  };
  loading: boolean;
  error: boolean;
  onRetry: () => void;
}

function ShipmentStatus({
  shipmentStatus,
  loading,
  error,
  onRetry,
}: ShipmentStatusProps) {
  const { t } = useTranslation();

  if (loading) {
    return (
      <div
        style={{
          background: colors.surface,
          border: `1px solid ${colors.border}`,
          borderRadius: radius.lg,
          padding: space.lg,
          boxSizing: "border-box",
          width: "100%",
        }}
      >
        <Skeleton width="30%" height={24} />

        <div style={{ marginTop: space.sm }}>
          <Skeleton width="55%" height={18} />
        </div>

        <div style={{ marginTop: space.lg }}>
          <Skeleton width="25%" height={18} />
        </div>

        <div style={{ marginTop: space.sm }}>
          <Skeleton width="100%" height={10} borderRadius={radius.sm} />
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(5, minmax(0, 1fr))",
            gap: space.sm,
            marginTop: space.lg,
          }}
        >
          <Skeleton width="100%" height={90} borderRadius={radius.md} />
          <Skeleton width="100%" height={90} borderRadius={radius.md} />
          <Skeleton width="100%" height={90} borderRadius={radius.md} />
          <Skeleton width="100%" height={90} borderRadius={radius.md} />
          <Skeleton width="100%" height={90} borderRadius={radius.md} />
        </div>

        <div style={{ marginTop: space.md }}>
          <Skeleton width="30%" height={18} />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div
        style={{
          background: colors.surface,
          border: `1px solid ${colors.danger}`,
          borderRadius: radius.lg,
          padding: space.lg,
          minHeight: 250,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: space.sm,
          textAlign: "center",
        }}
      >
        <h3
          style={{
            color: colors.text,
            margin: 0,
          }}
        >
          {t("shipmentStatus.errorTitle")}
        </h3>

        <p
          style={{
            color: colors.textMuted,
            margin: 0,
          }}
        >
          {t("shipmentStatus.errorMessage")}
        </p>

        <Button type="button" variant="outline" size="lg" onClick={onRetry}>
          {t("shipmentStatus.retry")}
        </Button>
      </div>
    );
  }

  if (!shipmentStatus) {
    return (
      <div
        style={{
          color: colors.textMuted,
          padding: space.lg,
        }}
      >
        {t("shipmentStatus.empty")}
      </div>
    );
  }
  const total = shipmentStatus.total;

  const pendingPercentage =
    total === 0 ? 0 : (shipmentStatus.pending / total) * 100;

  const inTransitPercentage =
    total === 0 ? 0 : (shipmentStatus.in_transit / total) * 100;

  const deliveredPercentage =
    total === 0 ? 0 : (shipmentStatus.delivered / total) * 100;

  const delayedPercentage =
    total === 0 ? 0 : (shipmentStatus.delayed / total) * 100;

  const cancelledPercentage =
    total === 0 ? 0 : (shipmentStatus.cancelled / total) * 100;

  const deliveredPercentageLabel = formatPercentage(
    deliveredPercentage / 100,
  );

  return (
    <Card className="w-full">
      <CardHeader>
        <CardTitle>{t("shipmentStatus.title")}</CardTitle>
        <p className="text-sm text-muted-foreground">
          {t("shipmentStatus.description")}
        </p>
      </CardHeader>
      <CardContent>
        <div style={{ marginBottom: space.lg }}>
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              marginBottom: space.sm,
            }}
          >
            <span
              style={{
                color: colors.textMuted,
                fontSize: 13,
              }}
            >
              {t("shipmentStatus.deliveryProgress")}
            </span>

            <span
              style={{
                color: colors.textMuted,
                fontSize: 13,
                fontWeight: 600,
              }}
            >
              {deliveredPercentageLabel}
            </span>
          </div>

          <div
            style={{
              display: "flex",
              height: 10,
              background: colors.border,
              borderRadius: radius.sm,
              overflow: "hidden",
            }}
            role="img"
            aria-label={`${t("shipmentStatus.deliveryProgress")}: ${deliveredPercentageLabel}`}
          >
            <div
              style={{
                width: `${pendingPercentage}%`,
                background: colors.warning,
              }}
            />

            <div
              style={{
                width: `${inTransitPercentage}%`,
                background: colors.primary,
              }}
            />

            <div
              style={{
                width: `${deliveredPercentage}%`,
                background: colors.success,
              }}
            />

            <div
              style={{
                width: `${delayedPercentage}%`,
                background: colors.danger,
              }}
            />

            <div
              style={{
                width: `${cancelledPercentage}%`,
                background: colors.textMuted,
              }}
            />
          </div>
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(5, minmax(0, 1fr))",
            gap: space.sm,
          }}
        >
          {[
            {
              label: t("shipmentStatus.pending"),
              value: shipmentStatus.pending,
              color: colors.warning,
            },
            {
              label: t("shipmentStatus.inTransit"),
              value: shipmentStatus.in_transit,
              color: colors.primary,
            },
            {
              label: t("shipmentStatus.delivered"),
              value: shipmentStatus.delivered,
              color: colors.success,
            },
            {
              label: t("shipmentStatus.delayed"),
              value: shipmentStatus.delayed,
              color: colors.danger,
            },
            {
              label: t("shipmentStatus.cancelled"),
              value: shipmentStatus.cancelled,
              color: colors.textMuted,
            },
          ].map((item) => (
            <div
              key={item.label}
              style={{
                border: `1px solid ${colors.border}`,
                borderRadius: radius.md,
                padding: space.md,
                minWidth: 0,
              }}
            >
              <div
                style={{
                  color: colors.textMuted,
                  fontSize: 12,
                  overflowWrap: "anywhere",
                }}
              >
                {item.label}
              </div>

              <div
                style={{
                  color: item.color,
                  fontSize: 22,
                  fontWeight: 700,
                  marginTop: space.xs,
                }}
              >
                {formatNumber(item.value)}
              </div>
            </div>
          ))}
        </div>

        <div
          style={{
            color: colors.textMuted,
            fontSize: 13,
            marginTop: space.md,
          }}
        >
          {t("shipmentStatus.totalShipments")}: {formatNumber(shipmentStatus.total)}
        </div>
      </CardContent>
    </Card>
  );
}

export default ShipmentStatus;
