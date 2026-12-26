FROM node:20-alpine AS build

ARG CLIENT_APP=user
ENV VITE_CLIENT_APP=$CLIENT_APP

WORKDIR /app
COPY package.json package-lock.json ./
COPY apps ./apps
COPY packages ./packages

RUN npm ci --no-audit --no-fund && npm run build -w @salebot/${CLIENT_APP}-web

FROM nginx:1.27-alpine
ARG CLIENT_APP=user
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/apps/${CLIENT_APP}-web/dist /usr/share/nginx/html
EXPOSE 80
