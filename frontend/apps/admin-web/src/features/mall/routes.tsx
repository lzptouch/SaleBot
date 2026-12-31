import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const MallDashboardPage = lazy(() => import("./pages/MallDashboardPage"));
const MallProductsPage = lazy(() => import("./pages/MallProductsPage"));
const MallOrdersPage = lazy(() => import("./pages/MallOrdersPage"));
const MallOperationsPage = lazy(() => import("./pages/MallOperationsPage"));
const MallAssetsPage = lazy(() => import("./pages/MallAssetsPage"));
const MallContentPage = lazy(() => import("./pages/MallContentPage"));
const MallTeamAdminPage = lazy(() => import("./pages/MallTeamAdminPage"));
const MallBargainAdminPage = lazy(() => import("./pages/MallBargainAdminPage"));
const MallSignAdminPage = lazy(() => import("./pages/MallSignAdminPage"));
const MallLuckdrawAdminPage = lazy(() => import("./pages/MallLuckdrawAdminPage"));
const MallMarketingAdminPage = lazy(() => import("./pages/MallMarketingAdminPage"));
const MallDistributionAdminPage = lazy(() => import("./pages/MallDistributionAdminPage"));
const MallFulfillmentPage = lazy(() => import("./pages/MallFulfillmentPage"));
const MallPlatformPage = lazy(() => import("./pages/MallPlatformPage"));

export const mallRoutes: RouteObject[] = [
  { path: "mall", element: <MallDashboardPage /> },
  { path: "mall/products", element: <MallProductsPage /> },
  { path: "mall/orders", element: <MallOrdersPage /> },
  { path: "mall/operations", element: <MallOperationsPage /> },
  { path: "mall/assets", element: <MallAssetsPage /> },
  { path: "mall/content", element: <MallContentPage /> },
  { path: "mall/team", element: <MallTeamAdminPage /> },
  { path: "mall/bargain", element: <MallBargainAdminPage /> },
  { path: "mall/sign", element: <MallSignAdminPage /> },
  { path: "mall/luckdraw", element: <MallLuckdrawAdminPage /> },
  { path: "mall/marketing", element: <MallMarketingAdminPage /> },
  { path: "mall/distribution", element: <MallDistributionAdminPage /> },
  { path: "mall/fulfillment", element: <MallFulfillmentPage /> },
  { path: "mall/platform", element: <MallPlatformPage /> },
];
