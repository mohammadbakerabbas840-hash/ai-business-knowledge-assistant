
FROM php:8.5-cli

RUN apt-get update && apt-get install -y --no-install-recommends libpq-dev unzip supervisor \
    && docker-php-ext-install pdo_pgsql pcntl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=composer:2 /usr/bin/composer /usr/bin/composer

WORKDIR /app

COPY . .

RUN composer --version && composer install --no-dev --prefer-dist --no-interaction --optimize-autoloader \
    && printf 'upload_max_filesize=10M\npost_max_size=12M\n' > "$PHP_INI_DIR/conf.d/uploads.ini"

COPY supervisord.conf /etc/supervisor/supervisord.conf

ENV PORT=10000

EXPOSE 10000

CMD ["/bin/sh", "-c", "php artisan migrate --force && exec /usr/bin/supervisord -c /etc/supervisor/supervisord.conf"]
