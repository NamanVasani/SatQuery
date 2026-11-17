# SatQuery AI frontend (development server; the app is a local workspace).
FROM node:22-slim
# The Workers runtime behind the dev server needs system CA certificates.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /srv/app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
EXPOSE 3000
CMD ["npx", "vinext", "dev", "--port", "3000", "--host", "0.0.0.0"]
