# ---- stage 1: build frontend -------------------------------------------
FROM node:22-alpine AS webbuild
ARG VITE_RESEARCH_APP_URL=""
ENV VITE_RESEARCH_APP_URL=$VITE_RESEARCH_APP_URL
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install
COPY frontend/ ./
RUN npm run build

# ---- stage 2: python runtime -------------------------------------------
FROM python:3.12-slim
WORKDIR /srv
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=webbuild /web/dist ./static
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
