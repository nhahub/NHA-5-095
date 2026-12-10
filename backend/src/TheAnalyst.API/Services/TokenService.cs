using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text;
using Microsoft.IdentityModel.Tokens;
using TheAnalyst.API.Application.Abstraction;
using TheAnalyst.API.Domain;

namespace TheAnalyst.API.Services;

public sealed class TokenService : ITokenService
{
    private readonly IConfiguration _config;

    public TokenService(IConfiguration config) => _config = config;

    public (string Token, DateTime ExpiresAt) CreateToken(ApplicationUser user)
    {
        var minutes = _config.GetValue<int?>("Jwt:AccessTokenExpirationMinutes");
        var hours = _config.GetValue<int?>("Jwt:ExpiryHours");
        var expiresAt = minutes is > 0
            ? DateTime.UtcNow.AddMinutes(minutes.Value)
            : DateTime.UtcNow.AddHours(hours is > 0 ? hours.Value : 2);

        var signingKey = _config["Jwt:SigningKey"];
        if (string.IsNullOrWhiteSpace(signingKey))
            signingKey = _config["Jwt:Key"];

        var key = new SymmetricSecurityKey(
            Encoding.UTF8.GetBytes(!string.IsNullOrWhiteSpace(signingKey)
                ? signingKey
                : throw new InvalidOperationException("Jwt:SigningKey or Jwt:Key is not configured.")));

        var claims = new[]
        {
            new Claim(JwtRegisteredClaimNames.Sub, user.Id.ToString()),
            new Claim(JwtRegisteredClaimNames.Email, user.Email ?? ""),
            new Claim(JwtRegisteredClaimNames.GivenName, user.DisplayName),
            new Claim(JwtRegisteredClaimNames.Jti, Guid.NewGuid().ToString())
        };

        var token = new JwtSecurityToken(
            issuer: _config["Jwt:Issuer"],
            audience: _config["Jwt:Audience"],
            claims: claims,
            expires: expiresAt,
            signingCredentials: new SigningCredentials(key, SecurityAlgorithms.HmacSha256));

        return (new JwtSecurityTokenHandler().WriteToken(token), expiresAt);
    }

    public (string RawToken, string TokenHash, DateTime ExpiresAt) CreateRefreshToken()
    {
        var rawBytes = RandomNumberGenerator.GetBytes(48);
        var rawToken = Convert.ToBase64String(rawBytes)
            .Replace('+', '-')
            .Replace('/', '_')
            .TrimEnd('=');
        var days = _config.GetValue<int?>("Jwt:RefreshTokenExpirationDays")
            ?? _config.GetValue<int?>("Jwt:RefreshExpiryDays")
            ?? 7;
        return (rawToken, HashRefreshToken(rawToken), DateTime.UtcNow.AddDays(Math.Clamp(days, 1, 90)));
    }

    public string HashRefreshToken(string rawToken)
    {
        var bytes = SHA256.HashData(Encoding.UTF8.GetBytes(rawToken));
        return Convert.ToHexString(bytes);
    }
}
