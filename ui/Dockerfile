FROM nginx:1.27-alpine

# Static console — no build step, no bundler, no node_modules.
COPY public/ /usr/share/nginx/html/

# nginx:alpine renders anything in this directory with envsubst at startup,
# so GATEWAY_URL can be pointed at any gateway without rebuilding the image.
COPY nginx.conf /etc/nginx/templates/default.conf.template

ENV GATEWAY_URL=http://gateway:8000
ENV NGINX_ENVSUBST_TEMPLATE_SUFFIX=.template

EXPOSE 80
