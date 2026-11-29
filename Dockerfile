# The published map: static files plus an nginx weather cache. Coolify builds this file as is.
FROM nginx:1.27-alpine
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY site/index.html /usr/share/nginx/html/index.html
COPY site/render.webp /usr/share/nginx/html/render.webp
COPY site/og.jpg /usr/share/nginx/html/og.jpg
COPY site/card-test.html /usr/share/nginx/html/card-test.html
COPY site/boats.json /usr/share/nginx/html/boats.json
COPY site/styles /usr/share/nginx/html/styles
COPY site/map_files /usr/share/nginx/html/map_files
EXPOSE 80
