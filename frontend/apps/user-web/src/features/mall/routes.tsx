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

export const mallRoutes: RouteObject[] = [
  { path: "mall", element: <MallHomePage /> },
  { path: "mall/products/:productId", element: <MallProductDetailPage /> },
  { path: "mall/cart", element: <MallCartPage /> },
  { path: "mall/checkout", element: <MallCheckoutPage /> },
  { path: "mall/coupons", element: <MallCouponsPage /> },
  { path: "mall/orders", element: <MallOrderListPage /> },
  { path: "mall/orders/:orderId", element: <MallOrderDetailPage /> },
  { path: "mall/favorites", element: <MallFavoritesPage /> },
];
