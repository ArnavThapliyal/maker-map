FROM node:26-slim

WORKDIR /app/web

# Dependencies first so source changes don't invalidate the cached layer.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Read by the browser, so it must be a URL the host can reach, not a Compose service name.
ENV VITE_API_URL=http://localhost:8000

EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173"]
