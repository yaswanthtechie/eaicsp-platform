import { render, screen, cleanup } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import ExportCsvButton from "../components/export/ExportCsvButton";
import i18n from "../i18n";
import type { ShipmentStatus } from "../types/dashboard";

const shipments: ShipmentStatus = {
  total: 0,
  pending: 0,
  in_transit: 0,
  delivered: 0,
  delayed: 0,
  cancelled: 0,
} as ShipmentStatus;

const initialLanguage = i18n.language;

afterEach(async () => {
  cleanup();
  await i18n.changeLanguage(initialLanguage);
});

describe("ExportCsvButton role access", () => {
  it("offers supplier export to the CEO in English", async() => {
    await i18n.changeLanguage("en");

    render(
      <ExportCsvButton
        role="ceo"
        inventory={[]}
        productNames={{}}
        warehouseNames={{}}
        suppliers={[]}
        shipments={shipments} />,
    );

    expect(
      screen.getByRole("option", {
        name: i18n.t("export.suppliers"),
      }),
    ).toBeInTheDocument();
  });

  it("does not offer supplier export to a warehouse manager in English", async() => {
    await i18n.changeLanguage("en");

    render(
      <ExportCsvButton
        role="warehouse_manager"
        inventory={[]}
        productNames={{}}
        warehouseNames={{}}
        suppliers={[]}
        shipments={shipments}
      />,
    );

    expect(screen.queryByRole("option", { name: i18n.t("export.suppliers")})).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: i18n.t("export.inventory")})).toBeInTheDocument();
    expect(screen.getByRole("option", { name: i18n.t("export.shipments")})).toBeInTheDocument();
  });

  it("shows translated export options in Hindi", async () => {
    await i18n.changeLanguage("hi");

    render(
      <ExportCsvButton
        role="ceo"
        inventory={[]}
        productNames={{}}
        warehouseNames={{}}
        suppliers={[]}
        shipments={shipments}
      />,
    );

    expect(
      screen.getByRole("option", {
        name: i18n.t("export.suppliers"),
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("option", {
        name: i18n.t("export.inventory"),
      }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("option", {
        name: i18n.t("export.shipments"),
      }),
    ).toBeInTheDocument();
  });
});