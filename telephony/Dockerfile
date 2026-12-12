FROM alpine:3.20
RUN apk add --no-cache asterisk
COPY conf/ /etc/asterisk/
COPY start.sh /start.sh
RUN sed -i 's/\r$//' /start.sh /etc/asterisk/*.conf && chmod +x /start.sh
CMD ["/start.sh"]
