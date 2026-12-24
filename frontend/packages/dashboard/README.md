# Executive Dashboard

## Project Structure

frontend/
└── packages/
    └── dashboard/
        └── e2e/
        |     ├── dashboard.auth.spec.ts
        |     ├── dashboard.mocked.spec.ts
        |     ├── live-alerts.spec.ts
              └── dashboard.spec.ts
        └── src/
            ├──api/
            |    ├── auth.ts
            |    ├── kpis.ts
            |    ├── inventory.ts
            |    ├── supplierScorecard.ts
            |    └── dashboardGraphql.ts
            ├── components/
            │   ├── AlertsPanel.tsx
            |   ├── AnalyticsKpiPanel.tsx
            |   ├── ErrorBoundary.tsx
            │   ├── ForecastChart.tsx
            │   ├── InventoryHeatmap.tsx
            │   ├── InventoryTable.tsx
            │   ├── ForecastAccuracy.tsx
            │   ├── InventoryHealth.tsx
            |   ├── NarrativeInsights.tsx
            |   ├── PWAUpdatePrompt.tsx
            │   ├── SupplierRisk.tsx
            │   ├── ShipmentStatus.tsx
            │   ├── SupplierRiskDistribution.tsx
            │   ├── DashboardFilters.tsx
            |   ├── KpiGrid.tsx
            |   ├── OfflineBanner.tsx
            │   ├── Skeleton.tsx
            |   ├── visuallyHidden.ts
            |   ├── Login.tsx
            |   ├── export/
            │   |   ├── ExportCsvButton.tsx
            |   |   └── ExportPdfButton.tsx
            |   └── ui/
            │       ├── badge.tsx
            │       ├── button.tsx
            |       ├── calendar.tsx
            |       ├── card.tsx
            |       ├── checkbox.tsx
            |       ├── input.tsx
            |       ├── popover.tsx
            |       ├── separator.tsx
            |       └── select.tsx
            ├── pages/
            |   ├── Incidents.tsx
            |   └── SupplierScorecard.tsx
            ├── graphql/
            │   ├── client.ts
            |   ├── queries.ts
            |   ├── schema.graphql
            |   └── types.tsx
            ├── hooks/
            │   ├── useWebSocket.ts
            |   └── useOnlineStatus.tsx
            │
            ├── mock-server/
│           |     └── graphqlMockPlugin.ts
            ├── mocks/
            |   ├── api.ts
            |   ├── dashboardMock.ts
            │   ├── forecast.ts
            |   ├── forecastAccuracy.ts
            │   ├── inventory.ts
            │   ├── inventoryHealth.ts
            |   ├── inventoryResponses.ts
            │   ├── shipments.ts
            │   ├── supplierRisk.ts
            |   ├── user.ts
            │   └── wsServer.ts
            │
            ├── types/
            │   ├── forecast.ts
            │   └── dashboard.ts
            │
            ├── test/
            │   ├── AlertsPanel.test.tsx
            |   ├── alertEventContracts.test.ts
            |   ├── AlertDetailsDrawer.test.tsx
            |   ├── AnalyticsKpiPanel.test.tsx
            |   ├── App.role.test.tsx
            |   ├── authRefresh.test.ts
            |   ├── clearUserData.test.ts
            |   ├── ExportCsv.test.tsx
            |   ├── ExportCsvButton.test.tsx
            |   ├── ExportPdf.test.tsx
            │   ├── ForecastChart.test.tsx
            |   ├── Insights.test.tsx
            │   ├── InventoryHeatmap.test.tsx
            |   ├── Incidents.test.tsx
            │   ├── InventoryTable.test.tsx
            │   ├── DashboardFilters.test.tsx
            │   ├── ForecastAccuracy.test.tsx
            │   ├── InventoryHealth.test.tsx
            |   ├── inventory.test.ts
            |   ├── kpiSnapshot.test.tsx
            |   ├── kpis.test.ts
            |   ├── mergeAlerts.test.ts
            |   ├── mergeIncidents.test.ts
            |   ├── OfflineBanner.test.tsx
            |   ├── PWAUpdatePrompt.test.tsx
            |   ├── setup.ts
            |   ├── SupplierRiskDistribution.test.tsx
            │   ├── SupplierRisk.test.tsx
            |   ├── SupplierScorecard.test.tsx
            |   ├── SupplierScorecardOffline.test.tsx
            |   ├── dashboardGraphql.test.tsx
            │   ├── AlertMapper.test.tsx
            |   ├── theme.test.tsx
            |   ├── useOnlineStatus.test.tsx
            |   └── useWebSocket.test.ts
            ├── utils/
            |   ├── clearUserData.ts
            │   ├── exportCsv.ts
            |   ├── exportPdf.ts
            |   ├── insights.ts
            |   ├── alertMapper.ts
            |   ├── analyticsKpiSnapshot.ts
            |   ├── mergeAlert.ts
            |   ├── mergeIncidents.ts
            |   ├── supplierScorecardSnapshot.ts
            │   └── kpiSnapshot.ts
            │
            ├── App.tsx
            ├── main.tsx
            ├── index.css
            ├── theme.tsx
            ├── vite-env.d.ts
            └── tokens.ts
        ├── playwright.c3.config.ts
        ├── playwright.auth.config.ts
        ├── playwright.config.ts
        ├── playwright.mocked.config.ts

# 1. What I Built

I built an **Executive Dashboard** using React + TypeScript to give a quick view of sales forecasts, inventory, supplier risk, shipments, and important alerts.

The dashboard includes:

* **Sales Forecast Chart** using Recharts with confidence bands and zoom.
* **Inventory Table** with search, low-stock filtering, and inventory details.
* **Inventory Heatmap** for warehouse and category inventory status.
* **Real-time Alert Panel** using WebSocket.
* **KPI views** for forecast accuracy, inventory health, supplier risk, and shipment status.
* **Dashboard Filters** for warehouse, category, and date range with URL persistence.
* **Loading Skeletons** for better loading-state handling.
* **Error Boundary** for handling unexpected component errors at the widget level.
* **Virtualized Inventory Table** for efficiently displaying long lists.
* **Automated tests** for the main components and WebSocket hook.


# 2. Forecast Chart

The Forecast Chart shows sales forecast data using **Recharts**.

I added:

* **Forecast data filtering** based on the date range selected from the Dashboard Filters.
* **Actual and forecast values** with a **confidence band** to show the expected forecast range.
* **Brush zoom** to focus on a specific section of the chart.
* **Loading, empty, and error states** for better handling of different data conditions.

The chart allows an executive to focus on a specific forecast period using the common dashboard date filter.

The forecast also safely handles an empty dataset. Default values are calculated only after checking that forecast data exists, so an empty forecast correctly reaches the empty state instead of causing an error before the component renders.


# 3. Inventory Table

The Inventory Table shows inventory details for each SKU. I used the shared  shadcn/ui Table and Badge components from the UI library.

It also has SKU search bar and a low-stock filter so users can quickly find items that need attention.

When no SKU matches the search, the empty state is passed correctly to the shared Table component. However, the empty-state styling currently comes from the shared UI component, so its background/color does not fully match the dashboard theme.

The inventory mock dataset was expanded to 12000 rows so that the **virtualization** implementation is exercised with a meaningful dataset rather than only a small number of records.

The table uses react-window so that only the rows required for the visible scroll area are rendered instead of rendering all 12000 rows at once.

The Inventory Table also has a simulated failure path so its error state can be reached and tested instead of being an unreachable UI state.

# 4. Inventory Risk & Reorder Planning

### Inventory Heatmap

The inventory heatmap is implemented as a grouped warehouse status view. Each SKU is grouped by warehouse and uses status colors (healthy, warning, critical) to make inventory risk easy to scan.

It is intentionally not a continuous color-intensity heatmap because the current mock inventory data does not provide a normalized numeric metric suitable for intensity scaling.

The warehouse groups are derived from the available inventory data so SKUs from other warehouses are not silently omitted.

For this round, virtualization was added to the Inventory Heatmap so only the visible rows are rendered instead of rendering the entire inventory list at once. This helps the component handle large datasets more efficiently.

A 10k+ inventory dataset was also used to check that the heatmap remains usable at a larger scale. Memoization was added to avoid unnecessary recalculations and re-renders.

The Inventory Heatmap also has a simulated failure path so its error state can be reached and tested.

I considered adding an Inventory Risk & Reorder Planning view to give executives more actionable information about stock.

The idea is to show:

* Current stock
* Days remaining
* Reorder timing
* Recommended reorder quantity

For example: SKU-000007 → 8 days remaining → reorder before stock out.

The current inventory data includes average daily demand, so days remaining can be calculated. However, the current dashboard does not yet implement the full reorder planning view or recommended reorder quantity calculation.

This could be added later to help executives plan orders before a stock out instead of reacting only when stock is already low.


# 5. WebSocket and Alerts

I implemented a reusable `useWebSocket` hook to manage the WebSocket connection.

The mock WebSocket server runs on:

`ws://localhost:8080`

The server sends fake alerts to simulate real-time inventory events.

The WebSocket hook handles:

* Connection status.
* Receiving alerts.
* Disconnection.
* Automatic reconnection.
* Exponential backoff.
* Maximum retry attempts.
* Final failure state after all retry attempts are exhausted.

The Alert Panel displays the received alerts with their:

* Type
* Message
* Severity

The `useWebSocket` hook exposes a `failed` flag. The flag becomes `true` when the configured maximum retry attempts are reached. `AlertsPanel` uses this state to render its error UI, making the WebSocket error state reachable and testable.

This allows executives to see important inventory events as they happen and provides a visible error state when the WebSocket can no longer reconnect.

### Mock WebSocket Development Only

The mock WebSocket server is used only during development.

It is started only when `import.meta.env.DEV` is true, so the mock server is not started in the production build.

`mock-socket` is kept as a development dependency because it is only required for the mock WebSocket server and tests.

### Live Alerts and WebSocket Event Handling

The dashboard uses the reusable `useWebSocket` hook to receive real-time alerts. During development, the mock WebSocket server runs at `ws://localhost:8080` and simulates events based on the dashboard WebSocket contract.

The dashboard supports the following six event types:

| Event type | Purpose | Gateway-provided severity |
|---|---|---|
| `inventory.stock.low` | Reports low or depleted inventory | Critical when stock is depleted; otherwise Warning |
| `iot.anomaly.detected` | Reports detected IoT anomalies | Low: Info; Medium: Warning; High/Critical: Critical |
| `supplierrisk.score.changed` | Reports supplier risk-tier changes | Warning when risk increases; otherwise Info |
| `eta.shipment.predicted` | Reports predicted shipment delays | Info |
| `forecast.batch.completed` | Reports forecast batch completion | Partial: Warning; Success: Info |
| `data.pipeline.completed` | Reports data pipeline completion | Info |

Severity is calculated by the API Gateway and provided as a top-level `severity` field in the WebSocket event envelope.The dashboard reads `message.severity` through `src/utils/alertMapper.ts` and does not calculate severity from the event type or payload.

The Alerts Panel displays Critical, Warning, and Info badges with icons and shared design tokens. Critical alerts appear first. Users can filter alerts by All, Critical, Warning, or Info. Missing or unknown severity defaults to Info.

### WebSocket Contract and Mock Events

The mock WebSocket server is implemented in `src/mocks/wsServer.ts`. It provides sample events for all six supported event types so the dashboard can be tested without a live analytics backend.

The event handling supports the contract's event envelope, including event type, event version, event ID, occurrence timestamp, producer, and payload.

The event-version validator accepts the supported v1 representations (`1`, `"1"`, and `"1.0"`). Timestamps are parsed using JavaScript date handling, allowing valid UTC timestamp representations such as `Z` and `+00:00`. The optional `trace_id` field is supported.

The IoT anomaly mock follows the reviewed contract, including episode and sensor identifiers, warehouse, severity, message, anomaly timestamps, peak score, threshold, flagged count, closure reason, top features, and model version.

### Reconnection and Failure Handling

The `useWebSocket` hook manages connection status, incoming events, disconnections, and automatic reconnection.

The reconnection strategy uses exponential backoff, starting at approximately one second and increasing the delay up to a maximum of 30 seconds. The hook limits retry attempts and exposes a failure state when reconnection attempts are exhausted. The Alerts Panel displays an error state when the connection cannot be restored.

The WebSocket mock server is started only in development mode. The mock implementation is not intended to replace the production analytics WebSocket service.

### Live Alerts Test Coverage

The alert-related tests cover:

- Event-to-alert mapping using top-level gateway severity.
- Critical, Warning, and Info severity mapping.
- Missing and unknown severity fallback to Info.
- Severity badge labels, icons, and token-based styling.
- Critical-first alert ordering.
- Severity filtering.
- WebSocket connection states and incoming events.
- Duplicate-event handling and reconnection behavior.
- Exponential backoff and failure after the retry limit.

Relevant test files include:

- `src/test/AlertsPanel.test.tsx`
- `src/test/useWebSocket.test.tsx`
- `src/test/AlertMapper.test.tsx`

Run the focused alert tests using:

```powershell
npx vitest run src/test/AlertsPanel.test.tsx src/test/useWebSocket.test.tsx src/test/AlertMapper.test.tsx
```

The latest reported targeted test run passed all 32 tests across these three files.


# 6. KPI Views and Dashboard Filters

### Forecast Accuracy

* Shows forecast accuracy values along with the corresponding dates.
* Displays a **90% target** to compare actual forecast performance against the expected accuracy level.
* Helps executives quickly understand forecast performance over time.

### Inventory Health

* Shows inventory status as **Healthy, Low Stock, and Critical**.
* Clicking a status provides detailed inventory information, including **stock, days remaining, and status**.
* Helps identify which inventory items need attention.

### Supplier Risk

* Shows supplier risk information including the **supplier name, risk score, confidence, and sentiment breakdown**.
* The sentiment breakdown includes **positive, negative, and neutral** values.
* Provides a quick summary of the supplier's overall risk and supporting information.

### Shipment Status

* Shows shipment information including **total, pending, in-transit, delivered, delayed, and cancelled** shipments.
* Displays the shipment progress using a **progress bar**.
* Helps executives quickly understand the current logistics and shipment status.

### Supplier Risk Distribution

* Displays a **bar chart** showing suppliers and their corresponding risk levels.
* Makes it easier to compare risk across different suppliers.
* Helps identify suppliers with higher risk levels that may need attention.

### Dashboard Filters

* Provides **warehouse, category, and date range** filters.

* Filter selections are persisted in the **URL**, so the selected dashboard state is maintained.

* The **URL is the single source of truth** for the dashboard filter state.

* Browser **Back/Forward navigation** correctly synchronizes the URL with the filter controls.

* The **Forecast Chart, Inventory Table, and Inventory Heatmap** update based on the selected filters.

* **Inventory Health** receives the selected warehouse and category filters and updates its inventory calculations accordingly.

* The **low-stock filter** is persisted in the URL and can be toggled through the Low Stock KPI.

* Clicking a KPI updates the **selected KPI state in the URL** and provides a drill-down to the relevant dashboard section.

* Filter and drill-down state is preserved when the dashboard is refreshed or shared through its URL.


### GraphQL Data Access Layer
A thin API layer was added under `src/api/` to provide a clear data-access boundary between the dashboard and its data sources.

The dashboard now uses Apollo Client with GraphQL for dashboard data.

GraphQL is served by a local mock server (`src/mock-server/graphqlMockPlugin.ts`), a Vite plugin that executes real queries against `schema.graphql` in both `npm run dev` and `npm run preview`.

I moved away from MSW because it only ran in development, so the production PWA had no GraphQL data. MSW's service worker also competes with the PWA service worker for the same scope.

The current flow is:

```text
Dashboard Component
↓
Apollo Client
↓
GraphQL Query
↓
/graphql
↓
Vite GraphQL Mock Plugin
↓
schema.graphql
↓
dashboardMock.ts
↓
Apollo Response
↓
Dashboard Component
```

This keeps the dashboard components independent of the mock-data implementation. When the real GraphQL backend is available, the local Vite GraphQL mock layer can be replaced with the real GraphQL endpoint while keeping the GraphQL query and response contract unchanged.


### KPI Cross-Filtering Limitation

The dashboard filters are implemented and working for the data sources that contain the required filter fields.

For **Supplier Risk** and **Shipment Status**, the current mock data was based on the supplier-risk and shipment data provided for the project. These datasets do not currently contain a specific **warehouse** or **category** field, so applying warehouse/category filters to these two KPIs would not produce a meaningful result.

Because of this, **Supplier Risk and Shipment Status cross-filtering is currently partial** rather than being artificially filtered with unrelated values.

In the next round, I plan to extend the mock data with the required warehouse/category dimensions and then connect these two KPI views to the dashboard filters. This will allow the Supplier Risk and Shipment Status results to change correctly when the user selects different filters.

I kept the current implementation aligned with the available source data rather than adding assumptions that are not present in the original dataset.


### Error Boundary

I implemented **separate Error Boundary instances around individual dashboard widgets**.

This prevents an error in one component from causing the entire dashboard to disappear. If a widget encounters an unexpected rendering error, only that widget shows its error state while the remaining dashboard continues to work.

Each protected widget also provides a retry action so the user can attempt to render the component again.


# 7. Combined Round 7+8+9 Features

### Auto-Generated Narrative Insights

### Narrative Insights

Narrative insights are calculated from the dashboard data and displayed as plain-English summaries.

The insights update  when the underlying dashboard data changes. For example, changing the delayed shipment count from 10 to 50 updates the related insight.

The insight logic is maintained in `src/utils/insights.ts`, while `NarrativeInsights.tsx` displays the generated text.

The current implementation generates insights from the inventory, supplier, and shipment data instead of using completely fixed values.

The insight names the smallest group of warehouses that together hold at least half of the low-stock items. Warehouses tied at the cut-off are always included together, and if every warehouse is tied, the insight says items are spread evenly.

Examples include:

* The percentage of inventory items that need reorder.
* Highest-contributing warehouse or warehouse for low-stock inventory.
* Supplier risk information.
* Shipment status information.


### Role-Based Views

The dashboard supports two roles:

* `ceo`
* `warehouse_manager`

In real authentication mode, the role is read from the `role` claim in Rahul's Platform JWT after successful login.

In mock authentication mode, the role can be changed through the URL using the role query parameter:

    ?role=ceo
    ?role=warehouse_manager

In real authentication mode, the dashboard reads the role from the Platform JWT and renders the corresponding view. In mock authentication mode, it reads the role from the URL.

The `ceo` view provides executive-level information such as inventory, supplier risk, shipments, and  related dashboard insights.

The `warehouse_manager` view focuses on inventory and warehouse-related information and does not display supplier-risk information that is not relevant to that role.

If a warehouse manager does not have a warehouse assigned, the dashboard displays "No warehouse is assigned to this user." instead of showing data from all warehouses.

The dashboard has been tested with real Platform authentication for both supported roles to verify that the correct role-based view is rendered.

The role structure is kept consistent between mock authentication and real Platform authentication, using the same `ceo` and `warehouse_manager` role names.

`?role=` is a development/demo switch for mock authentication only. It is not used to determine the role after real Platform Login.In real authentication mode,the role  comes from Platform's JWT (`role` claim), using the same role names as Rahul's `Role` enum.

# Round 14 — Real Authentication

## Real Login Flow

The Executive Dashboard now supports real authentication using Rahul's Platform service.

The authentication flow is:

```text
Login
  ↓
Platform Auth API
  ↓
JWT
  ↓
role claim
  ↓
Role-based Dashboard
```

Authentication requests are kept inside the dashboard `src/api/` layer.

The Platform authentication endpoints used by the dashboard are:

* `POST /api/v1/auth/login`
* `POST /api/v1/auth/refresh`
* `POST /api/v1/auth/logout`

The main authentication files are:

```text
src/
├── api/
│   └── auth.ts
├── components/
│   └── Login.tsx
└── ...
```

`Login.tsx` provides the login form and handles the username/password submission.
`auth.ts` contains the API calls for login, refresh, logout.

The access token is stored in the dashboard authentication session and refreshed before it expires.

## Real Role-Based Authentication

The previous Round 9-11 mocked role flow has been updated to use the `role` claim from the real Platform JWT.

Both supported roles were verified with the real Platform service:

* `ceo`
* `warehouse_manager`

After successful login, the dashboard reads the authenticated role and renders the corresponding role-based view.

## Token Refresh and Logout

The dashboard refreshes the access token before it expires using the Platform refresh endpoint.

A minimum interval between token refresh attempts prevents repeated refresh requests when the client clock is inaccurate.

During logout:

1. Clears the local user data and authentication session.

2. Sends the logout request to the Platform service.

3. Returns the user to the login screen.

If the Platform logout request fails, the local logout remains complete.

If a token refresh finishes after logout, its result is ignored to prevent restoring the logged-out session.

If the refresh fails or the session has expired, the user is returned to the login screen with a session-expired message. If the authentication service is unavailable, the dashboard keeps the user signed in and retries the refresh later.

## Authentication Error Handling

The real authentication flow handles the following cases:

* **Wrong password** → displays an authentication error.
* **Expired session** → clears the session and returns the user to login.
* **Platform service unavailable** → displays an authentication service error instead of a blank screen.
* **Failed token refresh** → clears the session and requires the user to sign in again.

## Mock Authentication

The existing mocked authentication flow is still available for development when the Platform service is not running.

Set:

```env
VITE_USE_MOCK_AUTH=true
```

When mock authentication is enabled, the development role switch remains available:

```text
?role=ceo
?role=warehouse_manager
```

Real authentication is enabled with:

```env
VITE_USE_MOCK_AUTH=false
VITE_AUTH_BASE_URL=
```

The KPI and dashboard data continue to use the mocked GraphQL schema from Round 12-13. Only authentication is connected to the real Platform service in Round 14.

## CORS and Local Development

During the initial real-login integration, the browser reported:

```text
Access to fetch at 'http://127.0.0.1:8005/api/v1/auth/login'
from origin 'http://localhost:5173' has been blocked by CORS policy:
No 'Access-Control-Allow-Origin' header is present on the requested resource.
```

Rahul's Platform backend was not modified.

For local development, the dashboard uses a Vite proxy:

```text
Dashboard
localhost:5173
↓
/api/v1/auth
↓
Platform Service
localhost:8005
```

This allows the dashboard running on port `5173` to communicate with the Platform authentication service without the browser blocking the local request.

The Vite proxy is available only during development. Production builds and `npm run preview` require the Platform service to allow the dashboard origin through its CORS configuration.


## Authentication Testing

Real authentication is tested separately from the main dashboard E2E tests.

The authentication Playwright test is:

```text
e2e/dashboard.auth.spec.ts
```
The authentication Playwright configuration use`reuseExistingServer: false` to start a dedicated development server and `retries: 1` to retry failed tests once.

It contains 14 tests covering:

1. Real login with valid credentials.
2. Wrong-password error handling.
3. Authentication service unavailable.
4. HTTP 5xx responses from the service.
5. Expired session handling.
6. Refreshing the access token before expiry.
7. Refresh failure while the service is unavailable.
8. Invalid stored token handling.
9. CEO KPI visibility.
10. Warehouse manager KPI visibility.
11. Unsupported role handling.
12. Logout with a Bearer token and session cleanup.
13. Prevents repeated token refreshes when the client clock is ahead.
14. Ignores refresh responses that arrive after logout.

Ten tests use mocked platform responses and do not require the backend. Two tests use the real platform service and require TEST_AUTH_USERNAME and TEST_AUTH_PASSWORD. Configure these variables using a seeded local account; see .env.example. Never commit real credentials.

Run the authentication tests with:

```powershell
npm run test:e2e:auth
```
With no credentials configured, the expected result is 10 passed and 2 skipped. With the platform service running and valid test credentials configured, all 12 tests should pass.

Latest result:

**Authentication E2E: 12/12 passed**

The main dashboard Playwright tests continue to run separately:

```powershell
npm run test:e2e
```
## Token storage

Tokens are kept in `sessionStorage` (cleared when the tab closes; not shared across tabs).

Trade-off: any script running on the page can read it, so a XSS bug would expose the tokens. An httpOnly cookie set by the platform
service would avoid that, but needs backend changes. Tokens are never logged.

## Known gaps

* **Warehouse scope is still mocked.** The role comes from the real JWT, but a warehouse manager's warehouse still comes from `mocks/user.ts`, because the platform token only contains `sub`, `user_id` and `role`.Raised with Rahul:needs a `warehouse` claim or a `/me` endpoint.
* **MFA accounts** get a clear "not supported yet" message; there's no OTP screen.
* **Only `ceo` and `warehouse_manager`** have dashboard views. Other platform roles see "Your account's role does not have access to this dashboard."
* **The Vite proxy only works in `npm run dev`.** `npm run preview` / production builds need the platform service to allow this origin via CORS (reported to Rahul and the TL, with the error above).


### PDF and CSV Export

The dashboard supports exporting dashboard data in both PDF and CSV formats.

The export functionality is kept inside the `src/components/export/`,while the export logic is maintained in `src/utils/`.

The exported data follows the currently selected dashboard filters and role where applicable.

CSV export creates a downloadable with specified like inventory,supplier,shipment CSV file separately.CSV export applies proper CSV escaping and security hardening for values that could contain commas, quotes, or line breaks. Formula-injection protection is also applied to values beginning with spreadsheet formula characters.

PDF export creates a downloadable.The exported PDF contains role-appropriate dashboard information. For example, supplier-risk information is included for the `ceo` role and excluded from the `warehouse_manager` view.

### Accessibility

**Status:** keyboard and screen-reader fixes applied. Lighthouse recheck and NVDA walkthrough pending (last Lighthouse accessibility score: 90/100, from before the fixes).

What was fixed and tested:

* **Inventory Heatmap rows** are keyboard-reachable (`tabIndex=0`, `role="button"`) with a descriptive `aria-label` (SKU, product, stock, reorder point). Details appear on focus, Enter or Space, and hide on Escape.   Covered by 5 tests in `InventoryHeatmap.test.tsx`.
* The **product details panel** is announced to screen readers (`role="status"`, `aria-live="polite"`).
* **Loading, error and empty states** are announced (`aria-busy`, `role="alert"`, `role="status"`).
* All **filter and export controls** have accessible names (`aria-label`).
* **KPI cards** are real `<button>` elements, so they already work with the keyboard.

The last Lighthouse accessibility score was 90/100, recorded before the latest accessibility fixes.

The accessibility fixes have now been applied. A new Lighthouse audit and manual NVDA / VoiceOver walkthrough are still pending.

Remaining accessibility follow-up includes:

* Running a new Lighthouse accessibility audit after the fixes.

* Performing a manual NVDA / VoiceOver screen-reader walkthrough.

* Confirming the remaining ARIA structure, landmark, and status-color contrast issues are resolved.

These items are documented as pending verification rather than being marked as complete.

### Performance at Real Scale

The inventory mock data was expanded to support a large dataset of more than 12,000 inventory items.

The Inventory Table and Inventory Heatmap use virtualization so that the dashboard does not render every inventory item at the same time.

Memoization is used to reduce unnecessary calculations and renders. The Inventory Heatmap uses useMemo for grouped and derived data and useCallback for reusable status calculation functions such as getStatus and getStatusColor.

React Profiler measurements are used to record actual render performance while working with the large dataset.

This provides a real performance check at a scale closer to production data instead of testing only with a small mock dataset.


# 8. Testing

I added tests using **Vitest** and **React Testing Library**.

All component test files are organized inside the `src/test` folder.

Tests were added for:

* `AlertsPanel`
* `AlertMapper`
* `AnalyticsKpiPanel`
* `App.role`
* `ForecastChart`
* `InventoryHeatmap`
* `InventoryTable`
* `DashboardFilters`
* `ExportCsvButton`
* `Insights`
* `ExportCsv`
* `ExportPdf`
* `kpiSnapshot`
* `kpis`
* `theme`
* `ForecastAccuracy`
* `InventoryHealth`
* `SupplierRisk`
* `SupplierRiskDistribution`
* `ShipmentStatus`
* `useWebSocket`

The tests cover:

* Loading states.
* Empty states.
* Error states.
* User interactions.
* Dashboard filter behavior.
* Inventory filtering.
* KPI behavior.
* Role-based dashboard views.
* Narrative Insights.
* CSV export.
* PDF export.
* WebSocket connection states.
* Receiving alerts.
* Reconnection.
* Exponential backoff.
* Maximum retry failure.

WebSocket tests also cover reconnect and backoff behavior, including retry attempts, increasing retry delays, successful reconnection, and failure after the maximum retry count is reached.

A `setup.ts` file is also included in the test folder for common test setup and configuration.


# 9. Challenges Faced

### Loading, Empty, and Error States

Initially, I was not familiar with handling these states. After understanding the pattern, I implemented them across the required views.

The error states were also updated so they have reachable failure paths rather than only existing as unused UI branches.

The WebSocket error state is triggered when the maximum retry attempts are exhausted. The other dashboard views have simulated failure paths so their error UIs can also be rendered and tested.

The current loading states use simulated delays around locally imported mock data. They demonstrate the required loading UI behavior, but are not connected to real backend request latency yet.

When real API integration is added, the loading state should be driven by the actual asynchronous request.

### Virtualized Inventory Table and Inventory Heatmap

For the Inventory Table and Inventory Heatmap, I used virtualization with `react-window` to handle long lists more efficiently.

Instead of rendering all rows at once, only the rows needed for the visible scroll area are rendered. As the user scrolls, the required rows are rendered.

### Memoization and React Profiler

I used React memoization techniques where appropriate to reduce unnecessary recalculation and rendering work.

The inventory filtering and inventory calculations use `useMemo` so that derived data is not recalculated when unrelated dashboard state changes.

I also added React `Profiler` measurements around the heavier dashboard components:

* `InventoryTable`
* `InventoryHeatmap`
* `ForecastChart`

The Profiler records both the actual render duration and the base duration for each render.

#### Recorded Profiler Measurements

The following measurements were recorded from the browser profiler while interacting with the dashboard and while real-time WebSocket updates were being received:

### Performance Measurements

Measured using React DevTools Profiler.

| **Component** | **Dataset size** | **Interaction measured** |**Actual duration** |
|---|---:|---|---:|
| InventoryTable | 12,000 items | Initial render | 9.50 ms |
| App | 12,000 items | Initial render | 9.00 ms |
| InventoryHeatmap | 12,000 items | Initial render | 4.60 ms |
| CartesianGrid | -- | Initial render | 3.90 ms |
| SupplierRisk | -- | Initial render | 2.50 ms |
| InventoryHealth | 12,000 items | Initial render | 2.30 ms |
| ShipmentStatus | -- | Initial render | 1.80 ms |

Before virtualization the heatmap measured about 122 ms, after virtualizing the item lists, only about 60 rows are in the DOM at once, which is why it now measures about 4.6 ms.

The profiler results show the measured dashboard components and their actual render durations for the recorded runs.

These measurements were captured directly using React DevTools Profiler and provide a baseline for future performance monitoring and optimization.

### Accessibility testing with keyboard and NVDA

During the accessibility hardening, I tested dashboard navigation using the keyboard and NVDA screen reader. I checked the alert announcements, severity levels, focus indicators, drawer navigation, and table accessibility. Critical alerts were correctly announced by NVDA, and keyboard interactions such as opening and closing the alert drawer, Escape handling, and focus navigation worked as expected. I also checked that the inventory table could be reached using the keyboard and that chart data remained accessible to screen readers.

These checks helped confirm that the accessibility improvements were working correctly during manual testing.


# 10. TypeScript Strict Mode

TypeScript strict mode is enabled for the dashboard.

This ensures that the TypeScript compiler performs stricter type checking during development and builds and helps prevent new type-safety issues from being introduced.

# 11. How to Run

Open the project in VS Code and run the following commands in the terminal:

```bash
cd frontend/packages/dashboard
npm install
npm run build
npm run dev
```

To run the complete test suite:

```bash
npm run test
```

Open the local development URL shown in the terminal, for example:

`http://localhost:5173`

The dashboard uses a mock WebSocket server during development:

`ws://localhost:8080`

The mock WebSocket server is development-only and is not started as part of the production build.

# 12. Current UI and Next Steps

`src/components/ui/` contains the shadcn/ui-based reusable components used throughout the dashboard.

The current dashboard UI is functional and uses **shadcn/ui components** for common ui elements such as buttons, cards, badges, inputs, checkboxes, popovers, selects, and calendar controls.

The existing shadcn/ui components are used to maintain consistent UI behavior and styling across the dashboard.

The current focus is on improving the overall UI consistency, spacing, alignment, responsiveness, and visual polish while continuing to reuse the existing shadcn/ui components where appropriate.

The functionality and dashboard logic are already implemented, so the next focus will be on improving the user experience and making the dashboard look more professional.

#### Profiler Recording Note

React DevTools Profiler was used to measure the dashboard rendering performance during actual interactions.

The measurements were captured while changing the warehouse filter, scrolling through the Inventory Heatmap, and receiving dashboard updates.

The performance test used the 12,000-item inventory dataset across 4 warehouses with virtualization and memoization enabled.

The recorded profiler measurements represent actual render activity captured during these interactions.


# Round 12-13

# Milestone 1 — Progressive Web App

The Executive Dashboard was converted into a Progressive Web App (PWA) with an installable app manifest, service worker caching, offline KPI snapshot support, and automatic refresh when the connection returns.

### PWA Manifest

The dashboard uses `vite-plugin-pwa` to generate the web app manifest and service worker during the production build.

The manifest includes:

* Application name: **Executive Dashboard**
* Short name: **Dashboard**
* Standalone display mode.
* PWA icons at **192x192** and **512x512**.
* Theme and background colors taken from the shared `tokens.ts` file.

This keeps the PWA configuration aligned with the existing dashboard design tokens.

### Service Worker and App Shell

A production service worker is generated during the Vite build.

The service worker precaches the dashboard application shell so the application resources can still be loaded when the device is offline.

The production build generated:

* `dist/sw.js`
* `dist/workbox-*.js`
* `dist/manifest.webmanifest`
* `dist/registerSW.js`

The service worker uses the PWA plugin's generated Workbox configuration rather than requiring a manually maintained service-worker implementation.

### Offline KPI Snapshot

The dashboard stores the most recently loaded KPI values and their timestamp in `localStorage`.

The snapshot contains:

* KPI title
* KPI value
* Last saved timestamp

The complete 12,000-item inventory dataset is not stored in localStorage. Only the KPI snapshot required by the offline requirement is persisted.

When the application is offline and a saved snapshot is available, the dashboard displays the saved KPI values and shows a clear status message such as:

> Offline, data from 07:10 PM

The timestamp is generated from the saved snapshot time rather than being hard-coded.

### Online Recovery

The dashboard listens for browser online/offline events.

When the application changes from offline to online, it automatically calls the dashboard API layer to refresh the inventory data.

After the refreshed data is received, the dashboard recalculates the KPI values and saves the latest snapshot.

This provides the following flow:

```text
Online
  ↓
Dashboard loads data
  ↓
KPI snapshot saved locally
  ↓
Connection lost
  ↓
Offline banner + last KPI snapshot displayed
  ↓
Connection restored
  ↓
Dashboard automatically refreshes
  ↓
New KPI snapshot saved
```

### PWA Verification

The PWA behavior was manually verified using the production preview build.

Verification included:

* Production build completed successfully.
* Generated PWA manifest was present.
* Service worker files were generated in `dist/`.
* KPI snapshot was saved in browser Local Storage.
* Dashboard was switched to offline mode.
* Previously saved KPI values remained available.
* Offline banner displayed the saved timestamp.
* Connection was restored without manually refreshing the page.
* Dashboard automatically triggered a data refresh when the connection returned.

### PWA Run and Installation

To test the PWA installation, first create the production build and then start the Vite production preview:

```bash
npm run build
npm run preview
```

Open the preview URL shown in the terminal, usually:

```text
http://localhost:4173
```

The browser will show the PWA install option when the application meets the browser's installability requirements.

> **Note:** `npm run dev` is used for normal development, but PWA installation and service-worker behavior should be verified using the production build with `npm run preview`.


### Lighthouse Audit - Mobile

A Lighthouse audit was run against the production preview of the dashboard using Lighthouse **13.5.0** with mobile emulation.

| Category       |      Score |
| -------------- | ---------: |
| Performance    | **44/100** |
| Accessibility  | **90/100** |
| Best Practices | **96/100** |
| SEO            | **82/100** |

Lighthouse **12+ no longer includes a separate PWA category**. Therefore, PWA installability was verified separately using **Chrome DevTools → Application → Manifest**.

With the production preview running on `http://localhost:4173`, run:

```powershell
npx lighthouse http://localhost:4173 --output=html --output=json --output-path=./lighthouse/report
```

This generates the Lighthouse HTML and JSON reports under the `lighthouse/` directory.

### Performance Findings

The current Lighthouse Performance score is **44/100**. The main reasons identified by the audit are:

* **Large initial GraphQL response:** approximately **2.45 MB** was transferred by the `/graphql` request because the initial dashboard query currently returns the complete 12,000-item inventory dataset.
* **JavaScript execution:** the dashboard performs significant JavaScript work during initial loading. Lighthouse reported approximately **5.4 seconds of script evaluation** and approximately **1.6 seconds of Total Blocking Time (TBT)** on the mobile emulation run.
* **Largest Contentful Paint:** Lighthouse measured approximately **15.4 seconds**, with a significant portion of the delay occurring during element rendering.
* **Main-thread work:** approximately **7.3 seconds** of main-thread work was recorded.
* **Unused JavaScript:** Lighthouse identified approximately **137 KiB** of potentially unused JavaScript.
* **Network payload:** the total transferred payload was approximately **2.8 MB**, with the GraphQL response being the largest resource.
* **Forced reflow:** Lighthouse identified approximately **135 ms** of forced reflow during page execution.

Code splitting has already been applied to the heavier forecast components. `ForecastChart` and `ForecastAccuracy` are lazy-loaded so their JavaScript is not required in the initial dashboard bundle.

## `.gitignore`

Add:

```gitignore
lighthouse/report.report.html
lighthouse/report.report.json
```

## Performance Follow-Up

The following performance work remains as follow-up:

* Reduce the size of the initial GraphQL response, particularly the 12,000-item inventory payload.
* Consider server-side inventory pagination/filtering for the GraphQL API.
* Continue reducing initial JavaScript execution and main-thread work.
* Investigate remaining forced-reflow and rendering costs.
* Continue monitoring the initial bundle and dynamically loaded chart chunks.

These items are documented as follow-up work rather than being marked as fixed.


# Milestone 2 — GraphQL Client Layer

The Executive Dashboard data layer was migrated to Apollo Client using a local GraphQL mock server implemented as a Vite plugin.
### GraphQL Schema

A GraphQL schema was added under:

`src/graphql/schema.graphql`

The schema defines the dashboard data required by the application, including:

* KPIs
* Inventory
* Inventory health
* Forecast series
* Forecast accuracy
* Supplier risk
* Shipment status

The schema uses GraphQL non-null fields where the dashboard requires a value and nullable fields where the existing TypeScript model allows optional data.

### Apollo Client

Apollo Client was configured in:

`src/graphql/client.ts`

The application uses Apollo's `HttpLink` to send GraphQL requests to:

`/graphql`

Apollo's `InMemoryCache` is used for client-side GraphQL caching.

The application is wrapped with `ApolloProvider` in `main.tsx`.

### Local GraphQL Mock Server

The dashboard uses a local Vite GraphQL mock plugin located at:

`src/mock-server/graphqlMockPlugin.ts`

The plugin executes GraphQL queries against the local schema in:

`src/graphql/schema.graphql`

It is available in both `npm run dev` and `npm run preview`, so the production preview and PWA can use the same `/graphql` mock endpoint.

The request flow is:

Dashboard Component
        ↓
Apollo useQuery
        ↓
GraphQL GET_DASHBOARD query
        ↓
/graphql
        ↓
Vite GraphQL Mock Plugin
        ↓
schema.graphql
        ↓
dashboardMock.ts
        ↓
Apollo response
        ↓
Dashboard Component


### Component Data Access

Apollo queries are used by dashboard components instead of directly importing GraphQL mock data.

For example, the Forecast Chart uses:

`GET_DASHBOARD`

and reads the forecast series from the Apollo response.

The KPI section also reads KPI values from the GraphQL response.

This keeps the components independent of whether the underlying data is eventually provided by mocked GraphQL responses or a real backend service.

### Loading, Empty and Error States

The dashboard continues to support the required loading, empty, and error states.

Apollo's query state is used for loading and error handling.

For example:

* `loading` displays the loading state.
* `error` displays the error state.
* Empty GraphQL result arrays continue to display the appropriate empty state.

The Forecast Chart was migrated to Apollo while preserving its existing loading, empty, and error behavior.

### GraphQL Test Coverage

Apollo's `MockedProvider` is used in component tests where GraphQL data is required.

The Forecast Chart tests verify the GraphQL-driven states and behavior, including:

* Loading state.
* Successful GraphQL response.
* Date filtering.
* Empty forecast data.
* Empty filtered result.
* Zoom reset.
* Accessible loading state.
* Accessible error state.
* Accessible chart name.

The Forecast Chart test suite currently contains:

**9 tests — 9 passing**

### Verification

The Apollo + local GraphQL mock  integration was manually verified through the dashboard.

The GraphQL response successfully returned:

* **12,000** SKUs
* **45,800** total units
* **1,300** reorder items
* **2** alerts
* **16** forecast points
* **4** suppliers

This confirms that the dashboard can successfully request the mocked GraphQL endpoint through Apollo Client and render the returned data.

### Backend Replacement

The GraphQL mock layer is structured so that the mock implementation can later be replaced with a real backend GraphQL service.

The dashboard components do not need to know whether the response comes from the local mock server or the real backend. The GraphQL query and response contract remain the boundary between the UI and the data source.

The intended production flow is:

```text
Dashboard Component
        ↓
Apollo Client
        ↓
GraphQL Mock Plugin
        ↓
schema.graphql
        ↓
dashboardMock.ts
```

## Milestone 3 — Testing

The dashboard uses Vitest + React Testing Library for component and unit tests, and Playwright for end-to-end testing.


### Main E2E journeys

1. Open the dashboard and verify that KPIs are displayed.
2. Filter the dashboard by warehouse and drill into the Low Stock KPI.
3. Go offline and verify that the last saved KPI snapshot is displayed.
4. Simulate a failed GraphQL refresh after reconnecting and verify that the existing dashboard data remains visible.

### Run all tests

From a fresh clone, install dependencies the Playwright Chromium browser and run the complete test suite:

```powershell
npm ci
npx playwright install chromium
npm run test:all
```

This runs:

```powershell
npm run test
npm run test:e2e
```
### Latest Test Verification

Run the following commands to verify the dashboard:

- `npm run test` — Vitest unit and component tests.
- `npm run test:e2e` — Dashboard Playwright E2E tests.
- `npm run test:e2e:auth` — Authentication E2E tests (requires valid credentials).
- `npm run test:e2e:alerts` — Live Alerts WebSocket test.
- `npm run e2e` — R16-C3 mocked Dashboard E2E tests.

Additional checks:

- `npm run typecheck:e2e` — Type-checks E2E tests.
- `npm run lint` — Runs ESLint.
- `npm run build` — Builds the production dashboard.
- `npm run check:production-mocks` — Verifies development-only mock hooks are excluded from the production build.

## R15[C1] — KPI Widgets and Dashboard Mock Data Updates

As part of R15, Flow C — Live Dashboard, I implemented a KPI panel for displaying four supply-chain performance metrics: Fill Rate, Inventory Stockouts, Open Purchase Orders, and On-Time Delivery.

### 1. KPI Implementation

- **API integration (`src/api/kpis.ts`):** Added KPI data-fetching logic, mock and real API modes, bearer-token authentication, response validation, error handling, and response mapping.
- **KPI panel (`src/components/AnalyticsKpiPanel.tsx`):** Added four KPI cards with percentage and number formatting, status-based colors, loading skeletons, empty and error states, and Refresh/Retry actions.
- **Mock KPI data:** Added mock responses so the dashboard can display KPI values during development and demonstrations while the backend endpoint is unavailable.
- **Snapshot fallback:** Saved the last successfully loaded KPI values in browser `localStorage` so previously loaded values can be displayed when a subsequent API request fails.
- **Configuration:** Added support for `VITE_USE_MOCK_KPIS` to select mock or real API data and `VITE_KPI_API_BASE_URL` to configure the API base URL.

### 2. KPI Test Files

Created tests for the KPI API and dashboard panel:

- `src/test/kpis.test.ts` — Tests KPI API behavior, response validation, response mapping, and mock/real API handling.
- `src/test/AnalyticsKpiPanel.test.tsx` — Tests KPI panel rendering and UI behavior, including loading, error handling, and displayed KPI values.

### 3. Dashboard Mock Data and Canonical Identifiers

Updated dashboard mock data to align with the canonical seed-data identifiers instead of relying on legacy warehouse IDs such as `WH001` and `WH002`.

- Used canonical warehouse identifiers such as `WH-BLR-01`, `WH-BOM-01`, `WH-CCU-01`, `WH-DEL-01`, `WH-HYD-01`, and `WH-MAA-01`, where applicable to the seed data.
- Updated inventory mock data to use canonical SKU and warehouse identifiers and corresponding product details not updated in C2 will update as per seed data.
- Kept SKU and warehouse information aligned with the inventory display requirements.
- Updated related mock files where required for dashboard data consistency.

Relevant mock files include:

- `src/mocks/inventory.ts`
- `src/mocks/inventoryHealth.ts`
- `src/mocks/user.ts`
- `src/mocks/wsServer.ts`

### 4. API Contract and Integration Flow

The planned KPI endpoint is:

`GET /api/v1/analytics/kpis`

The dashboard integration flow is:

Dashboard KPI Panel → `fetchKpiDashboard()` → API response validation → `mapKpiResponse()` → KPI cards.

The endpoint and agreed backend contract are not yet ready for full integration. Mock mode allows the dashboard to display KPI values without depending on the live endpoint. Real API mode is available for integration testing when the backend is ready.

### 5. Expected Behavior

- Display four KPI cards using mock data when mock mode is enabled.
- Validate API responses before mapping them into the KPI cards.
- Display loading, empty, and error states appropriately.
- Allow users to refresh or retry KPI loading.
- Use the saved KPI snapshot as a fallback when a request fails.
- Support canonical SKU and warehouse identifiers in the updated dashboard mock data.

### 6. Testing

The KPI API and panel have dedicated test files:

- `src/test/kpis.test.ts`
- `src/test/AnalyticsKpiPanel.test.tsx`

Run the relevant tests from `frontend/packages/dashboard`:

```powershell
npx vitest run src/test/kpis.test.ts src/test/AnalyticsKpiPanel.test.tsx
```

Run the TypeScript check with:

```powershell
npx tsc --noEmit
```

### 7. Outcome and Remaining Dependency

The dashboard can demonstrate the four KPI cards using mock data while the backend endpoint is being finalized. The KPI API layer, UI states, snapshot fallback, tests, and canonical mock-data updates provide the foundation for switching to the real endpoint.

**Remaining dependency:** Validate the real API integration against the finalized backend endpoint and contract when they become available.

## R15 [C3] — Real-Time Alerts Integration and Playwright E2E Testing

As part of R15, Flow C — Live Dashboard, I implemented and tested the real-time alert flow using the Platform Analytics Gateway WebSocket endpoint.

### 1. Real WebSocket Integration

The dashboard uses the reusable `useWebSocket` hook in:

`src/hooks/useWebSocket.ts`

The hook connects to the real gateway WebSocket endpoint:

`ws://127.0.0.1:8000/api/v1/analytics/kpis/real-time`

The endpoint can be configured using the `VITE_ALERTS_WS_URL` environment variable.

The connection flow is:

```text
Executive Dashboard
        ↓
useWebSocket hook
        ↓
getAuthSession()
        ↓
Read access_token
        ↓
Append token to WebSocket URL
        ↓
Analytics Gateway WebSocket
        ↓
Receive analytics event
        ↓
Validate event envelope
        ↓
Remove duplicate events
        ↓
alertMapper.ts
        ↓
AlertsPanel
        ↓
Display real-time alert
```

### 2. Authentication and Event Validation

- The WebSocket connection uses the existing authenticated session from `getAuthSession()`.
- The access token is added to the WebSocket URL as a query parameter.
- Incoming messages are parsed as JSON and validated before processing.
- The hook supports inventory updates and the R15-M1 analytics event envelope.
- Supported event-version representations include `1`, `"1"`, and `"1.0"`.
- Optional `trace_id` values are supported.
- Malformed messages are ignored instead of being passed to the dashboard.

### 3. Event Deduplication

The hook prevents duplicate alerts from being processed.

- Analytics events are deduplicated using their `event_id`.
- IoT anomaly events use their `episode_id` as the deduplication key when available.
- The hook retains up to 100 recently seen event keys to limit memory usage.

### 4. Reconnection and Failure Handling

The WebSocket hook handles connection failures and unexpected disconnections.

- Automatically attempts to reconnect when the connection closes unexpectedly.
- Uses exponential backoff, starting at approximately one second and increasing up to 30 seconds.
- Limits automatic reconnection attempts using the configured `maxRetries` value.
- Exposes `connected`, `isConnecting`, and `failed` states to the UI.
- Provides a `retryConnection` action for manually retrying a failed connection.
- Handles specific gateway close codes:
  - `4401` — Authentication failure; stops automatic retries and exposes the retry state.
  - `4403` — Access forbidden; stops automatic retries.
  - `4429` — Rate limited; waits 60 seconds before retrying.
  - `1000` — Normal closure; does not reconnect.

The current hook exposes a failure state for authentication errors. Automatic token refresh before reconnecting after a `4401` response remains a separate integration requirement.

### 5. C3 Anomaly Demonstration

The real-time alert flow was tested using the backend anomaly demonstration command:

```powershell
make demo-anomaly
```

This triggers a simulated cold-chain anomaly event through the backend event pipeline.

The dashboard receives the event through the real gateway WebSocket, validates it, maps it into an alert, and displays it in the Alerts Panel.

The expected alert is:

`Cold-Chain Anomaly`

### 6. Playwright End-to-End Test

Added a dedicated Playwright test:

`e2e/live-alerts.spec.ts`

The test verifies the real-time anomaly alert flow against the gateway rather than relying only on the mock WebSocket server.

The test covers:

1. Starting the dashboard with real authentication test credentials.
2. Connecting to the real Analytics Gateway WebSocket endpoint.
3. Verifying that the WebSocket connection opens.
4. Triggering the backend anomaly demonstration.
5. Waiting for the `Cold-Chain Anomaly` alert to appear.
6. Verifying that the alert arrives within the required 10-second window.
7. Cleaning up the test process and resources.

The dedicated configuration is:

`playwright.c3.config.ts`

Run the C3 real-mode test from `frontend/packages/dashboard`:

```powershell
$env:ALERTS_E2E_MODE = "real"
npm run test:e2e:alerts
```

Real-mode testing requires the backend gateway and valid test authentication credentials to be available.

### 7. C3 Test Result

**Latest reported result: 1/1 Playwright C3 test passed.**

The test successfully verified that the dashboard could receive and display the `Cold-Chain Anomaly` alert through the real gateway WebSocket within the 10-second requirement.

### 8. Mock and Real WebSocket Modes

The mock WebSocket server in `src/mocks/wsServer.ts` remains available for local development and component testing.

The mock server runs only in development mode. The real-mode C3 test connects to the Analytics Gateway instead of depending on the mock event server.

This keeps development testing separate from real gateway integration testing.


### 9. Outcome

The dashboard now supports both mock WebSocket events for development and real gateway WebSocket events for integration testing.

The C3 Playwright test verifies the complete anomaly alert path, from triggering the backend demonstration to displaying the resulting alert in the Executive Dashboard.

The C3 Playwright test can be executed using a single command from the repository root.

**Prerequisites**

- Docker services must be running.
- Seed data must be available.
- The seeded CEO account password must be configured in `E2E_PASSWORD`.
- The Analytics Gateway WebSocket must be accessible.

**Start the environment and seed data**

```bash
make up && make seed
```

Set `E2E_PASSWORD` to the seeded CEO account password.

**Run the live-alerts E2E test**

From the repository root:

```bash
make e2e-alerts
```

This command changes to the dashboard package and runs the dedicated Playwright configuration using:

```bash
npm run test:e2e:alerts
```

**Mock-only verification**

To run the alert test in mock mode from the dashboard directory:

```bash
ALERTS_E2E_MODE=mock
npm run test:e2e:alerts
```

On Windows PowerShell:

```powershell
$env:ALERTS_E2E_MODE = "mock"
npm run test:e2e:alerts
```

The live mode verifies the real gateway integration, while mock mode allows local verification without depending on the live analytics event pipeline.

## R15 [C4] - JWT Refresh and WebSocket Reconnection

- Handles WebSocket `4401` authentication failures by refreshing the JWT.
- Reconnects WebSocket using the updated access token.
- Prevents repeated refresh attempts within 60 seconds.
- Stops automatic retries and exposes Retry if token refresh fails.
- Uses a shared in-flight refresh promise to prevent concurrent refresh requests.
- Added unit tests for refresh success, failure, retry protection, and concurrent refresh handling.

## R15 [C5] — Live Alert Severity Badges

### Covered
- Added Critical, Warning, and Info severity badges with icons.
- Used theme tokens for badge colours.
- Read severity from the top-level WebSocket message (`message.severity`).
- Added severity sorting, displaying Critical alerts first.
- Added filters for All, Critical, Warning, and Info.
- Defaulted missing or unknown severity to Info.
- Kept severity classification in the API Gateway; the frontend does not calculate severity.
- Added tests for severity mapping, fallback behaviour, badge display, sorting, and filtering.

## R15 [C6] — Alert Details Drawer

### 1. Goal

Added an Alert Details Drawer to the Executive Dashboard.

When a planner clicks an alert, a drawer opens on the right side and shows more information about why the alert was generated. The planner does not need to leave the dashboard.

### 2. How It Works

- Click an alert to open its details.
- Press **Enter** to open an alert using the keyboard.
- Press **Escape** to close the drawer.
- Click the **Close** button to close it.
- After closing, keyboard focus returns to the alert that was selected.

### 3. What the Drawer Shows

The drawer displays:

- Alert severity (Critical, Warning, or Info).
- Event date and time.
- Event type.
- Producer name.
- Event version.
- Trace ID, if available.
- Other details related to the alert.

It supports these six event types:

| Event type | Information shown |
|---|---|
| `inventory.stock.low` | Product and stock details |
| `iot.anomaly.detected` | Sensor, warehouse, and anomaly details |
| `supplierrisk.score.changed` | Supplier and risk changes |
| `eta.shipment.predicted` | Shipment and expected arrival details |
| `forecast.batch.completed` | Forecast batch and completion status |
| `data.pipeline.completed` | Data pipeline and completion details |

The drawer uses the top-level `severity` field received from the WebSocket event. This follows the C5 implementation. The frontend does not calculate severity itself.

### 4. Handling Missing and Unknown Data

The drawer also handles incomplete or new event data.

- If an optional field is missing, it displays **Not available** instead of `undefined`.
- If an unknown event type arrives, it displays the available payload fields as readable key-value pairs.
- The drawer does not crash or remain blank when it receives an unsupported event.

### 5. Styling

- Uses the existing design tokens from `src/tokens.ts`.
- Follows the dashboard's existing colours, spacing, and styling.
- Reuses the severity badges implemented in C5.

### 6. Tests

Added and updated tests in:

- `src/test/AlertDetailsDrawer.test.tsx`
- `src/test/AlertsPanel.test.tsx`

Tests cover:

1. Displaying details for all six supported event types.
2. Displaying unknown event payloads.
3. Showing **Not available** for missing fields.
4. Opening the drawer by clicking an alert.
5. Opening the drawer using Enter.
6. Closing the drawer using Escape.
7. Closing the drawer using the Close button.
8. Returning focus to the selected alert after closing.

The existing AlertsPanel tests also check that C5 features still work, including severity sorting, filtering, and automatic alert dismissal.

Run the focused tests:

```powershell
npx vitest run src/test/AlertsPanel.test.tsx src/test/AlertDetailsDrawer.test.tsx
```

### 7. Outcome

Planners can now click an alert and see why it was generated without leaving the dashboard. The drawer supports keyboard controls, displays event details, and safely handles missing or unknown data.

## R15 [C7] – Inventory Product and Warehouse Name Integration

### API Endpoints

The dashboard uses these Inventory service endpoints through the API Gateway:

- `GET /api/v1/inventory/products` – Fetches product IDs and names.
- `GET /api/v1/inventory/warehouses` – Fetches warehouse IDs and names.

### Implementation Flow

1. `App.tsx` calls `fetchInventoryNames()` when the dashboard loads.
2. `src/api/inventory.ts` sends authenticated GET requests to both endpoints using the access token.
3. Requests use pagination (`limit=1000` and `offset`) to fetch all available records.
4. The API responses contain an `items` array and `total` count.
5. `inventory.ts` creates two lookup maps:
   - Product map: `sku_id → product name`
   - Warehouse map: `warehouse_id → warehouse name`
6. The lookup results are cached for the current access-token session.
7. `App.tsx` passes these maps to the dashboard components.
8. Components display names alongside IDs. If a name is unavailable or an API request fails, the dashboard falls back to displaying the ID.

### Data Flow Diagram

```text
        Dashboard Loads
               |
               v
       App.tsx calls
   fetchInventoryNames()
               |
               v
        src/api/inventory.ts
               |
        Authenticated GET
          Requests
          /       \
         v         v
    Products    Warehouses
     Endpoint    Endpoint
         |         |
         v         v
     Product    Warehouse
      Data        Data
         \         /
          v       v
       Create Lookup Maps
       SKU ID -> Name
       Warehouse ID -> Name
               |
               v
       Cache Lookup Data
               |
               v
       Pass Maps to App
               |
               v
       Dashboard Components
               |
               v
       Display Name + ID
       or ID Only (Fallback)
```

### Development Preview and API Configuration

The dashboard supports two modes through VITE_USE_MOCK_INVENTORY_NAMES in `.env.`

VITE_USE_MOCK_INVENTORY_NAMES=true – Uses synthetic mock product and warehouse names for development preview.

VITE_USE_MOCK_INVENTORY_NAMES=false – Uses the real Inventory service endpoints through the API Gateway.

## R15 [C8] — Supplier Risk Scorecard

### Overview

Implemented a Supplier Risk Scorecard to help buyers monitor supplier risk and delivery performance.

### Features

- Displays supplier name, supplier ID, risk score, and risk tier.
- Shows on-time delivery percentage and incidents in the last 12 months.
- Displays the top three risk reasons when a supplier is selected.
- Supports sorting, with highest-risk suppliers shown first by default.
- Displays **Not tracked** when on-time delivery data is unavailable.
- Handles loading, empty, and error states.
- Keeps available data visible when one API fails.

### API Integration

Integrated the following API Gateway endpoints:

- `GET /api/v1/suppliers/{supplier_id}/risk-score` — Supplier risk score, tier, and risk reasons.
- `GET /api/v1/inventory/suppliers/performance` — Supplier details and delivery performance.

### Routing and Navigation

- `/` — Executive Dashboard.
- `/suppliers` — Supplier Risk Scorecard.
- Added navigation between both pages using React Router.
- Supports direct URL access and browser Back/Forward navigation.

### Testing

Added tests for sorting, missing delivery data, supplier risk details, and API failure handling.

### Files Updated

- `src/pages/SupplierScorecard.tsx`
- `src/api/supplierScoreCard.ts`
- `src/test/SupplierScorecard.test.tsx`

### Backend Verification

- Verified the risk endpoint for 60 suppliers; three currently returned populated risk scores.
- Verified the performance endpoint for 60 suppliers; on-time delivery data was unavailable because no purchase orders were recorded.
- Missing backend data is displayed as unavailable instead of using fabricated values.

# R15 [C9] — Client KPI Dashboard

## Overview

Implemented the Client KPI Dashboard in the Executive Dashboard to display key supply-chain performance metrics using the Client KPI API.

The dashboard brings stock cover, supplier delivery performance, and sales trends together in one place.

## Implementation

### KPI Summary Tiles

Added three KPI tiles:

- **Stock Cover** – Displays stock coverage information.
- **Supplier On-Time %** – Displays the supplier on-time delivery percentage.
- **7-Day Sales Trend** – Displays sales performance over the last seven days.

### API Integration

Integrated the dashboard with:

`GET /api/v1/analytics/client-kpis`

API logic is maintained in `src/api/clientKpis.ts`, which handles data fetching, response validation, request timeouts, API errors, and mock data for development and testing.

### Stock Cover Details

Added an expandable stock-cover section with SKU-level information. Product and warehouse names are displayed alongside their IDs using existing Inventory API data. Missing names are handled safely.

### UI States

Implemented loading, empty, and error states, along with a retry action. Added a warning when the API response is marked as untrusted.

### Tests

Added dedicated test coverage:

- `src/test/ClientKpiTiles.test.tsx` – KPI tiles, stock-cover details, and UI states.
- `src/test/clientKpis.test.ts` – API fetching, response validation, timeout, and error handling.

Run the tests from `frontend/packages/dashboard`:

```powershell
npx vitest run src/test/ClientKpiTiles.test.tsx src/test/clientKpis.test.ts

# R16 [C1] — Dashboard Accessibility Hardening (WCAG 2.1 AA)

## Overview

Improved Executive Dashboard accessibility under R16, C1 (#429), focusing on keyboard navigation, screen-reader support, visual accessibility, accessible tables, and charts.

### 1. Keyboard Navigation & Focus

- Verified keyboard navigation using Tab and Shift+Tab.
- Improved logical navigation order across dashboard controls and interactive elements.
- Added a consistent visible focus indicator using `:focus-visible`.
- Added a focus color token in `src/tokens.ts` and corresponding CSS variable in `src/index.css`.
- Applied a 2px focus outline with offset for better visibility.

### 2. Alert Accessibility

- Added screen-reader announcements based on alert severity.
- Critical alerts use assertive announcements.
- Warning and Info alerts use polite announcements.
- Added a 3-second throttle to reduce excessive announcements.

### 3. Alert Details Drawer

- Improved keyboard accessibility and dialog behavior.
- Supports Escape to close the drawer.
- Traps keyboard focus inside the drawer.
- Returns focus to the triggering alert after closing.
- Verified drawer behavior manually using keyboard navigation and NVDA.

### 4. Table Accessibility

- Improved table headers and accessible table structures.
- Added `aria-sort` for Supplier Scorecard sorting.
- Added accessible names to sorting and expansion controls.
- Improved virtualized Inventory Table ARIA structure.
- Ensured interactive inventory rows are keyboard accessible.

### 5. Chart Accessibility

Added accessible data tables below charts to provide alternatives to visual chart data.

- **Forecast Chart:** Predicted, actual, and confidence-bound values.
- **Forecast Accuracy:** Accuracy and target values.
- **Supplier Risk Distribution:** Supplier counts by risk level.

### 6. Accessible Controls & States

- Improved accessible names and control states.
- Verified keyboard interaction for filters, KPI tiles, and interactive elements.
- Improved accessibility of loading, empty, and error states.
- Ensured alert severity is communicated through readable text, not just colors.
- Made Inventory Heatmap items keyboard accessible with Enter and Space.

### 7. Color Contrast Improvements

Reviewed dashboard colors against WCAG contrast requirements.

| Element | Before | After |
|---|---:|---:|
| Retry button text | 3.05:1 | 5.20:1 |
| Border against Surface | 1.23:1 | 3.02:1 |

- Improved Retry button text contrast.
- Updated border color from `#232B3E` to `#5B6680`.
- Reviewed success and danger badge contrast.

### 8. Automated Accessibility Checks

- Installed and configured `vitest-axe`.
- Added automated axe accessibility checks to applicable dashboard component tests.
- Covered dashboard views including Alerts, Supplier Scorecard, Inventory, Forecast Charts, Supplier Risk, and other rendered UI components.
- Excluded API, hooks, and utility-only tests where rendered UI is not applicable.

### 9. Manual Keyboard & NVDA Verification

- Keyboard navigation and visible focus — verified.
- Filter and KPI interactions — verified.
- Alert announcements and severity — verified.
- Drawer focus trap, Escape, and focus return — verified.
- Supplier table headings and sorting announcements — verified.
- Inventory table navigation — verified.

### Outcome

Improved keyboard accessibility, screen-reader support, contrast, table semantics, chart data accessibility, and automated accessibility coverage across the Executive Dashboard without changing business logic, API contracts, or data flows.

# R16 [C2] — PWA Offline Hardening

## Overview

Hardened the existing PWA to support offline dashboard access, API caching, service-worker updates, and recovery after network interruptions.

### 1. Service Worker and Updates

- Changed `registerType` from `autoUpdate` to `prompt`.
- Workbox precaches the application shell and static assets.
- Added an update prompt so users can reload when a new version is available.
- Retained the existing manifest and icons.

### 2. API Caching

Configured Workbox `NetworkFirst` caching for:

- `/api/v1/analytics`
- `/api/v1/inventory`
- `/api/v1/suppliers`

| Setting | Value |
|---|---|
| Cache name | `dashboard-api-cache` |
| Maximum entries | 100 |
| Cache expiry | 24 hours |
| Cached responses | HTTP 200 only |

Fresh network responses are preferred. Cached responses are used as a fallback when the network is unavailable.

### 3. Offline Data

The dashboard preserves the latest successful data for:

- Dashboard KPIs and analytics KPIs.
- Supplier Scorecard.
- Product and warehouse names.

An offline banner displays the saved data timestamp. Live alerts display **Live updates paused** when disconnected.

The Supplier Scorecard uses its saved snapshot when a network request fails or the server returns an HTTP 5xx error. Authentication errors such as HTTP 401 and 403 are displayed as errors instead of showing potentially outdated supplier data.

### 4. Reconnection

When connectivity returns:

- Dashboard data is refreshed.
- The offline banner clears when the connection is available and there is no server error.
- The existing WebSocket `retryConnection()` method is used when reconnection is needed.

### 5. Logout Cache Cleanup

Logout clears:

- Dashboard and analytics KPI snapshots.
- Supplier Scorecard snapshots.
- Product and warehouse name snapshots.
- The `dashboard-api-cache` runtime cache.
- The local authentication session.

The Workbox application-shell cache is preserved. Authentication tokens are not stored by the service worker.

### 6. Verification

- Verified offline dashboard loading and cached data.
- Verified offline banner and live-alert status.
- Verified data refresh and WebSocket recovery after reconnecting.
- Verified cache cleanup on logout.
- Production build completed successfully.

### 7. Testing and Run Commands

Run the following commands from `frontend/packages/dashboard`:

**Production build**

```powershell
npm run build
npm run preview
```

Open the preview URL(`http://localhost:4173`) shown in the terminal.
```

**Manual PWA verification**

Using Chrome DevTools:

1. Open **Application → Manifest** and verify the app name, icons, and installability.
2. Open **Application → Service Workers** and verify the service worker is activated.
3. Open **Application → Cache Storage** and verify `dashboard-api-cache` exists.
4. Load the dashboard, then enable **Network → Offline** and verify cached data and the offline banner.
5. Restore the connection and verify data refresh and WebSocket reconnection.
6. Log out and verify that the runtime API cache and local data snapshots are cleared.

### Lighthouse Results - Desktop

Lighthouse 13.5.0 — Desktop:

| Category | Score |
|---|---:|
| Performance | **77** |
| Accessibility | **99** |
| Best Practices | **96** |
| SEO | **82** |

Performance is 77 after lazy-loading Supplier Scorecard and Supplier Risk Distribution.

PWA installability and service-worker activation were verified separately in Chrome DevTools.

The Workbox cache uses URL-only cache keys through `cacheKeyWillBeUsed`. This prevents the original request's Authorization header from being retained in cached request entries. Verified using Chrome DevTools Cache Storage: cached requests had no Authorization header.


# R16 [C3] — Mocked Dashboard E2E Test Suite

## Overview

Implemented a separate Playwright E2E suite to test the Executive Dashboard without requiring backend services.

### 1. Configuration

- Added `playwright.mocked.config.ts` for mocked tests.
- Added the `npm run e2e` command.
- Runs tests headlessly using Chromium and a local Vite server.
- Captures screenshots and traces when tests fail.

### 2. API and WebSocket Mocking

- Used Playwright `page.route()` to mock API responses.
- Used `mock-socket` in `src/mocks/wsServer.ts` to simulate real-time alerts and WebSocket disconnections.
- Added development-only controls to push alerts and simulate connection drops.
- Verified mock controls are absent from the production JavaScript build.

### 3. Test Coverage

Added `e2e/dashboard.mocked.spec.ts` with 10 tests covering:

- Dashboard loading and KPI data.
- Real-time alerts and severity filtering.
- Alert details drawer interactions.
- Product and warehouse names with ID fallbacks.
- Supplier risk score sorting and API error handling.
- WebSocket disconnection and reconnection.

### 4. Verification

| Check | Result |
|---|---|
| Mocked Playwright E2E | 10/10 passed |
| Existing production E2E | 4/4 passed |
| Vitest | 309/309 passed in previous run |
| ESLint | Passed |
| Production build | Passed |

Both E2E suites completed within the three-minute target.

### Outcome

The dashboard now has an independent mocked E2E suite for testing its main user flows without backend services.

Run it from `frontend/packages/dashboard`:

```powershell
npm run e2e
```

# R16 [C4] — Dashboard Performance at Scale

## Overview

Improved the Executive Dashboard's ability to handle large numbers of real-time alerts while preserving the existing alert interactions and accessibility behavior.

### 1. Virtualized Alerts Panel

- Added virtualization to the Alerts Panel using `react-window`.
- Only the rows required for the visible scroll area are rendered instead of rendering the complete alert list.
- Preserved severity sorting, severity filtering, alert details drawer interactions, and keyboard navigation.
- Retained the existing screen-reader announcement behavior and focus restoration when the drawer closes.

### 2. Batched WebSocket Alert Updates

- Incoming alerts are accumulated in a pending batch before updating React state.
- The batch is processed together using `mergeAlerts()` and `startTransition()`.
- This avoids triggering a separate React state update for every incoming alert.
- The current batch flush interval is 1000 ms.

### 3. Configurable Alert Memory Limit

The maximum number of alerts retained in memory is configurable through:

```env
VITE_MAX_ALERTS=10000
```
- The default limit is 10,000 alerts.
- When the limit is reached, older alerts are removed first.
- ETA updates are deduplicated by shipment ID, and the newest valid prediction is retained.
- The alert limit is applied to both individual and batched updates.

The configuration is implemented in `src/config/alerts.ts`, and alert merging is handled in `src/utils/mergeAlert.ts`.

### 4. Code Splitting and Memoization

- Lazy-loaded heavier dashboard views and chart components to reduce the initial JavaScript loading requirement.
- Applied memoization to selected dashboard components to avoid unnecessary rendering.
- Added React Profiler instrumentation to measure component rendering during dashboard interactions.

### 5. Large-Scale Performance E2E Test

Added a performance scenario to:

`e2e/dashboard.mocked.spec.ts`

The scenario verifies:

- Loading 10,000 synthetic alerts.
- Sending approximately 50 incoming messages per second for 30 seconds.
- Keeping the number of rendered alert rows below 10 through virtualization.
- Interacting with the severity filter while messages are arriving.
- Measuring interaction input delay and checking that it remains below 100 ms.

Run the performance scenario from `frontend/packages/dashboard`:

```powershell
npx playwright test -c playwright.mocked.config.ts -g "handles 10,000 alerts"
```

Run the complete mocked E2E suite:

```powershell
npm run e2e
```

### 6. Configuration

The alert memory limit can be changed through `VITE_MAX_ALERTS` in the dashboard environment configuration.

The default is 10,000. Invalid or non-positive values fall back to the default.

### Outcome

The dashboard now supports a configurable 10,000-alert memory limit, batched incoming alert updates, and virtualized alert rendering. The mocked Playwright performance scenario verifies the dashboard under a sustained synthetic alert stream without changing existing backend contracts or endpoints.

# R16 [C5] — Anomaly Incidents View

## Overview

Implemented an Anomaly Incidents View in the Executive Dashboard to group related anomalies into incidents.

The `/incidents` page displays one row per `incident_id`. When an incident receives an update, its existing row is updated instead of creating a duplicate.

### 1. Incidents Dashboard

- Added a new `/incidents` page and **Anomaly Incidents** navigation link.
- Displays incident ID, SKU, warehouse name, anomaly type, state, severity, first seen, last seen, and anomaly count.
- Maps warehouse IDs to readable names, such as `WH-BLR-01` → `Bengaluru DC`.
- Lazy-loads the incidents page to reduce the initial dashboard bundle.
- Provides search, state filters, and severity filters.

### 2. Live Incident Updates

Extended the existing WebSocket handling to support `anomaly.incident` events.

- Validates incoming incident messages.
- Deduplicates events using `event_id`.
- Uses `incident_id` to identify incidents.
- Updates the existing row when a new event arrives.
- Keeps the latest valid incident snapshot instead of creating duplicate rows.
- Preserves existing alert handling, authentication, and WebSocket reconnection behavior.

### 3. Sorting and Incident Details

Incidents are displayed in this order:

1. Open
2. Updated
3. Resolved

Within each state, the most recently active incidents appear first.

Unknown states are displayed as received without crashing the dashboard.

Clicking an incident opens a details drawer showing its SKU, warehouse, anomaly type, state, severity, dates, anomaly count, and event information.

The drawer supports keyboard navigation, Escape to close, and focus management.

### 4. Styling and Accessibility

- Uses shared design tokens from `src/tokens.ts`.
- Displays readable state and severity labels.
- Provides accessible controls and dialog semantics.
- Supports keyboard interaction and focus management.

### 5. Mock Data and Testing

Added synthetic incident events to the development WebSocket mock server, covering open, updated, and resolved incidents.

Verified that:

- New incidents appear in the list.
- Updates modify the existing row without creating duplicates.
- Resolved incidents appear below active incidents.
- State and severity filters work.
- Unknown states display without errors.
- The details drawer opens correctly.
- WebSocket updates modify the same incident row.

### 6. Historical Incident Data

K5 (#454), the Anomaly and Incident Query API, has been merged.

Historical incident integration in the dashboard is still pending. The remaining work is:

- Access the incidents API through the Gateway endpoint.
- Load historical incidents using `GET /api/v1/incidents`.
- Load individual incident details using `GET /api/v1/incidents/{incident_id}`.
- Test historical data loading and verify that API results work correctly with live WebSocket updates.

Until this integration is complete, the incidents page displays live WebSocket data only:

**Live only: history not available yet**

### Outcome

The Executive Dashboard now supports incident-based monitoring with live updates, one row per incident, state and severity filters, open-first sorting, warehouse names, and an accessible details drawer.

**Pending:** Gateway endpoint integration and historical incident loading tests.

# R16 [C6] — Typed API Layer and Runtime Contract Validation

## Overview

Implemented a typed API layer for the Executive Dashboard using generated TypeScript types and runtime Zod validation.

The goal is to ensure that API responses and WebSocket messages are validated before the dashboard uses them. This helps detect backend contract changes and prevents invalid data from reaching dashboard components.

### 1. OpenAPI Type Generation

Configured `@hey-api/openapi-ts` to generate TypeScript types and Zod schemas from six OpenAPI contracts:

- `inventory.yaml`
- `analytics-kpis.yaml`
- `analytics-client-kpis.yaml`
- `supplier-risk.yaml`
- `anomaly-detection.yaml`
- `auth.yaml`

Generated files are maintained under:

`src/api/generated/`

The generator configuration is maintained in:

`openapi-ts.config.ts`

Generate the types and schemas using:

```powershell
npm run gen:api
```

Generated files are committed to the repository so the dashboard can use the contract types directly.

### 2. Runtime API Response Validation

Integrated generated types and Zod validation into the API layer.

The validation covers:

- Inventory product and warehouse responses.
- Analytics KPI responses.
- Client KPI responses.
- Supplier risk and supplier performance responses.
- Authentication refresh and logout responses.
- Dashboard GraphQL responses.

API response data is treated as `unknown` until it passes runtime validation.

Invalid responses are rejected with generic error messages. Warning logs do not include response payload values.

### 3. WebSocket Message Validation

Added WebSocket validation in:

`src/api/websocketSchemas.ts`

The validation covers:

- Analytics event envelopes.
- Inventory update messages.
- `anomaly.incident` events and their payloads.

Incoming WebSocket messages are validated before they reach the dashboard message handlers.

Malformed messages are ignored, and the WebSocket connection continues processing subsequent valid messages.

Unknown additional fields are accepted where the schemas support them, allowing compatible contract extensions without rejecting otherwise valid messages.

### 4. TypeScript Model Integration

Updated the dashboard's existing types to reuse validated types inferred from Zod schemas and generated API contracts where applicable.

This reduces duplicated handwritten API types and keeps the data-access layer aligned with the OpenAPI definitions.

The forecast model and dashboard-specific UI models remain separately defined where they are not directly represented by the six selected API contracts.

### 5. API Drift Detection

Added an API drift check:

`npm run check:api-drift`

The check regenerates API files from all six OpenAPI contracts into a temporary directory and compares them with the committed generated files.

If a contract changes without regenerating and committing the corresponding generated files, the check fails.

The existing event contract tests in `src/test/alertEventContracts.test.ts` are retained.

### 6. Error Handling

- Invalid API responses are rejected before being used by dashboard components.
- Invalid GraphQL responses produce a validation error.
- Malformed WebSocket messages are dropped without stopping later valid messages.
- Validation warnings use generic messages and do not log response payload values.
- Existing API fallback and retry behavior is preserved where applicable.

Run the API drift check:

```powershell
npm run check:api-drift
```

Generate API types:

```powershell
npm run gen:api
```

Run the complete unit and component test suite:

```powershell
npm run test
```

### Outcome

The Executive Dashboard now has generated API types, runtime response validation, WebSocket message validation, and automated OpenAPI drift detection.

This provides a stronger contract boundary between the dashboard and backend services while preserving existing dashboard behavior and API contracts.

# R16 [C7] — Shareable URL State and Saved Views

## Overview

Implemented shareable URL state and Saved Views in the Executive Dashboard.

Dashboard, Incidents, Suppliers, and Alerts pages now support URL-based state, allowing users to share links and restore their views.

### 1. URL State Management

- Implemented URL state for Dashboard, Incidents, Suppliers, and Alerts.
- Syncs filters, search, sorting, and pagination with URL query parameters.
- Preserves the existing `?role=` parameter.
- Validates query parameters and ignores invalid values.
- Supports browser Back and Forward navigation.

### 2. Shareable Deep Links

- Added alert deep links using `?alert={alert_id}`.
- Added incident deep links using `?incident={incident_id}`.
- Opens the corresponding details drawer when a valid ID is available.
- Supports restoring shared views after page reload.
- Handles unknown alert and incident IDs.

### 3. Saved Views

- Implemented Saved Views functionality.
- Supports saving, applying, renaming, and deleting views.
- Stores saved views separately for each user.
- Supports up to 20 saved views per user.
- Applying a saved view restores its URL state.
- Views saved before login use a shared fallback storage key because no authenticated user ID is available.
- Shared fallback views are cleared during logout; after login, saved views use a user-specific storage key.

### 4. User Data and Logout

- Added user-specific saved view storage.
- Clears saved view data during logout.
- Prevents saved views from carrying over between users.

### 5. Testing

Added tests covering:

- URL state parsing and validation.
- Saved Views creation, application, renaming, and deletion.
- Component behavior.
- Alert deep-link sharing between two browser pages.

### Outcome

The Executive Dashboard now supports shareable URLs, URL-based filters and sorting, deep links to alert and incident details, browser navigation, and user-specific Saved Views.

# R16 [C8] — English and Hindi Localisation

## Overview

Implemented English and Hindi localisation in the Executive Dashboard.

The dashboard now supports switching between English and Hindi, with Indian number, currency, and date/time formatting.

### 1. Internationalisation (i18n)

- Integrated `react-i18next` for translations.
- Added English (`en`) and Hindi (`hi`) translation catalogs.
- Moved user-visible text, labels, messages, and accessibility text into translation catalogs.
- Added English as the default fallback language.
- Handles missing translation keys with English fallback.

### 2. Language Preference

- Added a language switcher in the dashboard header.
- Saves the selected language separately for each user.
- Uses the browser language as the initial preference when supported.
- Clears language preference during logout.
- Updates the HTML `lang` attribute based on the selected language.

### 3. Indian Number and Date Formatting

- Added a central formatting utility.
- Supports Indian number grouping (12,34,567).
- Supports INR currency formatting.
- Supports percentage formatting.
- Formats dates and times using IST.
- Supports both `en-IN` and `hi-IN` locales.

### 4. CSV and PDF Exports

- Updated CSV export to use the central formatting utility.
- Updated PDF export to use the same formatting rules.
- Keeps exported values consistent with dashboard formatting.

### 5. Layout and Accessibility

- Updated dashboard components to support Hindi text.
- Checked KPI tiles, badges, and detail drawers for text overflow.
- Updated accessibility labels and messages for both languages.
- Added an ESLint rule to help prevent new hardcoded strings in JSX.

### 6. Testing

Added tests covering:

- Language switching between English and Hindi.
- Indian number grouping and currency formatting.
- IST date and time formatting.
- Missing translation fallback.
- Export formatting.
- Localisation component behaviour.

### Outcome

The Executive Dashboard now supports English and Hindi, user-specific language preferences, Indian number and currency formatting, IST date/time display, and consistent localisation across dashboard components and CSV/PDF exports.
