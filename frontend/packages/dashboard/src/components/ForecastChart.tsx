import {
    Area,
    Brush,
    CartesianGrid,
    ComposedChart,
    Legend,
    Line,
    ResponsiveContainer,
    Tooltip,
    XAxis,
    YAxis,
} from "recharts";
import { Button } from "@/components/ui/button";
import { memo, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { colors, space } from "../tokens";
import type { ForecastPoint } from "../types/forecast";
import {
  formatDate,
  formatNumber,
} from "../utils/formatting";
import Skeleton from "./Skeleton";
import { visuallyHidden } from "./visuallyHidden";
interface ForecastChartProps {
  startDate?: string;
  endDate?: string;
  data: ForecastPoint[];
  loading: boolean;
  error: boolean;
  onRetry: () => void;
}

function ForecastChart({
  startDate = "",
  endDate = "",
  data,
  loading,
  error,
  onRetry,
}: ForecastChartProps) {
  const { t } = useTranslation();
  
  const [zoomStart, setZoomStart] = useState<number | null>(null);
  const [zoomEnd, setZoomEnd] = useState<number | null>(null);
  const forecastData = data;
  const filteredData = useMemo(() => {
    return forecastData.filter((item) => {
      const matchesStart =
        !startDate || item.date >= startDate;

      const matchesEnd =
        !endDate || item.date <= endDate;

      return matchesStart && matchesEnd;
    });
  }, [forecastData, startDate, endDate]);

  const chartData = useMemo(() => {
    return filteredData.map((item) => ({
      ...item,
      band: item.upper_bound - item.lower_bound,
    }));
  }, [filteredData]);

  const handleResetZoom = () => {
    setZoomStart(null);
    setZoomEnd(null);
  };

  const handleZoomChange = (range: {
    startIndex?: number;
    endIndex?: number;
  }) => {
    if (
      range.startIndex !== undefined &&
      range.endIndex !== undefined
    ) {
      setZoomStart(range.startIndex);
      setZoomEnd(range.endIndex);
    }
  };

  if (loading) {
    return (
      <div
        style={{
          padding: space.lg,
        }}
        aria-busy="true"
        aria-label={t("forecastChart.loading")}
      >
        <Skeleton width="35%" height={28} />
        <div style={{ marginTop: space.sm }}>
          <Skeleton width="20%" height={16} />
        </div>
        <div style={{ marginTop: space.md }}>
          <Skeleton
            width="100%"
            height={400}
            borderRadius={10}
          />
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div
        role="alert"
        style={{
          color: colors.danger,
          padding: space.lg,
        }}
      >
        <p>{t("forecastChart.errorTitle")}</p>

        <Button 
          type="button"
          variant="outline"
          size="lg" 
          onClick={onRetry}
          aria-label={t("forecastChart.retry")}
        >
          {t("app.retry")}
        </Button>
      </div>
    );
  }

  if (forecastData.length === 0) {
    return (
      <div
        style={{
          color: colors.textMuted,
          padding: space.lg,
        }}
      >
        {t("forecastChart.noData")}
      </div>
    );
  }

  if (filteredData.length === 0) {
    return (
      <div
        style={{
          color: colors.textMuted,
          padding: space.lg,
        }}
      >
        {t("forecastChart.noDataForRange")}
      </div>
    );
  }

  return (
    <div style={{ width: "100%" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: space.md,
          marginBottom: space.md,
        }}
      >
        <div>
          <h2
            style={{
              color: colors.text,
              marginTop: 0,
              marginBottom: space.sm,
            }}
          >
            {t("forecastChart.title")}
          </h2>

          <div
            style={{
              color: colors.textMuted,
              fontSize: 14,
            }}
          >
            {startDate
              ? formatDate(startDate)
              : t("forecastChart.start")}
            {" "}{String.fromCharCode(8594)}{" "}
            {endDate
              ? formatDate(endDate)
              : t("forecastChart.end")}
          </div>
        </div>

        <Button
          type="button"
          variant="outline"
          size="lg"
          onClick={handleResetZoom}
          aria-label={t("forecastChart.resetZoom")}
        >
          {t("forecastChart.resetZoom")}
        </Button>
      </div>

      <div
        role="img"
        aria-label={t("forecastChart.chartLabel")}
        style={{
          width: "100%",
          height: 400,
        }}
      >
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={chartData}>
            <CartesianGrid stroke={colors.border} />

            <XAxis
              dataKey="date"
              stroke={colors.textMuted}
              tickFormatter={(value: string) => formatDate(value)}
            />

            <YAxis
              stroke={colors.textMuted}
              tickFormatter={(value: number) => formatNumber(value)}
            />

            <Tooltip
              labelFormatter={(label) => formatDate(String(label))}
              formatter={(value, name) => [
                value === null || value === undefined
                  ? t("common.notAvailable")
                  : formatNumber(Number(value)),
                name === "predicted"
                  ? t("forecastChart.predicted")
                  : name === "actual"
                    ? t("forecastChart.actual")
                    : String(name),
              ]}
            />

            <Legend
              formatter={(value) => {
                if (value === "predicted") {
                  return t("forecastChart.predicted");
                }

                if (value === "actual") {
                  return t("forecastChart.actual");
                }

                return value;
              }}
            />

            <Area
              type="monotone"
              dataKey="lower_bound"
              stackId="confidence"
              stroke="none"
              fill="transparent"
            />

            <Area
              type="monotone"
              dataKey="band"
              stackId="confidence"
              stroke="none"
              fill={colors.primary}
              fillOpacity={0.15}
            />

            <Line
              type="monotone"
              dataKey="predicted"
              stroke={colors.primary}
              strokeWidth={2}
              dot={false}
            />

            <Line
              type="monotone"
              dataKey="actual"
              stroke={colors.success}
              strokeWidth={2}
              strokeDasharray="5 5"
              dot={false}
            />

            <Brush
              dataKey="date"
              height={30}
              stroke={colors.primary}
              startIndex={zoomStart ?? 0}
              endIndex={
                zoomEnd ?? chartData.length - 1
              }
              onChange={handleZoomChange}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      <table style={visuallyHidden}>
        <caption>{t("forecastChart.tableCaption")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("forecastChart.date")}</th>
            <th scope="col">{t("forecastChart.predicted")}</th>
            <th scope="col">{t("forecastChart.actual")}</th>
            <th scope="col">{t("forecastChart.lowerBound")}</th>
            <th scope="col">{t("forecastChart.upperBound")}</th>
          </tr>
        </thead>
        <tbody>
          {filteredData.map((item) => (
            <tr key={item.date}>
              <td>{formatDate(item.date)}</td>
              <td>{formatNumber(item.predicted)}</td>
              <td>
                {item.actual === null || item.actual === undefined
                  ? t("common.notAvailable")
                  : formatNumber(item.actual)}
              </td>
              <td>{formatNumber(item.lower_bound)}</td>
              <td>{formatNumber(item.upper_bound)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default memo(ForecastChart);
