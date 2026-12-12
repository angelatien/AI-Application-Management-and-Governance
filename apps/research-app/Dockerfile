FROM node:22-alpine AS adminbuild
WORKDIR /web
COPY admin-frontend/package.json admin-frontend/package-lock.json* ./
RUN npm install
COPY admin-frontend/ ./
RUN npm run build

FROM node:22-alpine AS userbuild
WORKDIR /web
COPY user-frontend/package.json user-frontend/package-lock.json* ./
RUN npm install
COPY user-frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /srv
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY backend/sops ./sops
COPY backend/seed ./seed
COPY --from=adminbuild /web/dist ./static-admin
COPY --from=userbuild /web/dist ./static-user
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
