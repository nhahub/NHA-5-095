FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
WORKDIR /src
COPY TheAnalyst.API.csproj .
RUN dotnet restore
COPY . .
RUN dotnet publish -c Release -o /app/publish --no-restore

FROM mcr.microsoft.com/dotnet/aspnet:10.0
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd -r appuser && useradd -r -g appuser -u 10001 appuser
WORKDIR /app
COPY --from=build /app/publish .
RUN mkdir -p /certs /app/uploads && chown appuser:appuser /certs /app/uploads
ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080
USER appuser
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -sf http://localhost:8080/health || exit 1
ENTRYPOINT ["dotnet", "TheAnalyst.API.dll"]
