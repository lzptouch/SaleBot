import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const MallHomePage = lazy(() => import("./pages/MallHomePage"));
const MallProductDetailPage = lazy(() => import("./pages/MallProductDetailPage"));
const MallCartPage = lazy(() => import("./pages/MallCartPage"));
const MallCheckoutPage = lazy(() => import("./pages/MallCheckoutPage"));
const MallCouponsPage = lazy(() => import("./pages/MallCouponsPage"));
const MallOrderListPage = lazy(() => import("./pages/MallOrderListPage"));
const MallOrderDetailPage = lazy(() => import("./pages/MallOrderDetailPage"));
const MallFavoritesPage = lazy(() => import("./pages/MallFavoritesPage"));
const MallMemberPage = lazy(() => import("./pages/MallMemberPage"));
const MallContentPage = lazy(() => import("./pages/MallContentPage"));
const MallTeamPage = lazy(() => import("./pages/MallTeamPage"));
const MallTeamFoundPage = lazy(() => import("./pages/MallTeamFoundPage"));
const MallBargainPage = lazy(() => import("./pages/MallBargainPage"));
const MallBargainDetailPage = lazy(() => import("./pages/MallBargainDetailPage"));
const MallBargainLaunchPage = lazy(() => import("./pages/MallBargainLaunchPage"));
const MallSignPage = lazy(() => import("./pages/MallSignPage"));
const MallLuckdrawPage = lazy(() => import("./pages/MallLuckdrawPage"));
const MallDistributionPage = lazy(() => import("./pages/MallDistributionPage"));
const MallWithdrawPage = lazy(() => import("./pages/MallWithdrawPage"));
const MallRefundsPage = lazy(() => import("./pages/MallRefundsPage"));
const MallSelffetchShopsPage = lazy(() => import("./pages/MallSelffetchShopsPage"));

export const mallRoutes: RouteObject[] = [
  { path: "mall", element: <MallHomePage /> },
  { path: "mall/products/:productId", element: <MallProductDetailPage /> },
  { path: "mall/cart", element: <MallCartPage /> },
  { path: "mall/checkout", element: <MallCheckoutPage /> },
  { path: "mall/coupons", element: <MallCouponsPage /> },
  { path: "mall/orders", element: <MallOrderListPage /> },
  { path: "mall/orders/:orderId", element: <MallOrderDetailPage /> },
  { path: "mall/favorites", element: <MallFavoritesPage /> },
  { path: "mall/member", element: <MallMemberPage /> },
  { path: "mall/content", element: <MallContentPage /> },
  { path: "mall/team", element: <MallTeamPage /> },
  { path: "mall/team/found/:foundId", element: <MallTeamFoundPage /> },
  { path: "mall/bargain", element: <MallBargainPage /> },
  { path: "mall/bargain/activity/:bargainId", element: <MallBargainDetailPage /> },
  { path: "mall/bargain/launch/:launchId", element: <MallBargainLaunchPage /> },
  { path: "mall/sign", element: <MallSignPage /> },
  { path: "mall/luckdraw", element: <MallLuckdrawPage /> },
  { path: "mall/distribution", element: <MallDistributionPage /> },
  { path: "mall/distribution/apply", element: <MallDistributionPage /> },
  { path: "mall/distribution/team", element: <MallDistributionPage /> },
  { path: "mall/distribution/orders", element: <MallDistributionPage /> },
  { path: "mall/distribution/bills", element: <MallDistributionPage /> },
  { path: "mall/distribution/poster", element: <MallDistributionPage /> },
  { path: "mall/withdraw", element: <MallWithdrawPage /> },
  { path: "mall/withdraw/records", element: <MallWithdrawPage /> },
  { path: "mall/withdraw/accounts", element: <MallWithdrawPage /> },
  { path: "mall/search", element: <MallHomePage /> },
  { path: "mall/categories", element: <MallHomePage /> },
  { path: "mall/refunds", element: <MallRefundsPage /> },
  { path: "mall/selffetch/shops", element: <MallSelffetchShopsPage /> },
  { path: "mall/articles", element: <MallContentPage /> },
  { path: "mall/live", element: <MallContentPage /> },
  { path: "mall/policy/:code", element: <MallContentPage /> },
];
