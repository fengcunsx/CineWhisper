package movies

import (
	"fmt"
	"time"

	"movieAGI/go_backend/static"
	"movieAGI/go_backend/utils"
)

type RefreshTokenRequest struct {
	RefreshToken string `json:"refresh_token"`
}

type TokenResponse struct {
	Token        string `json:"token"`
	RefreshToken string `json:"refresh_token"`
	ExpiresAt    int64  `json:"expires_at"`
}

// RefreshToken validates a refresh token and returns new access + refresh tokens
func RefreshToken(refreshToken string) (*TokenResponse, error) {
	// Validate refresh token
	claims, err := utils.ValidateToken(refreshToken, static.GetRefreshSecret())
	if err != nil {
		return nil, fmt.Errorf("refresh token 无效: %w", err)
	}

	// Generate new access token (1 hour expiry)
	newToken, err := utils.GenerateTokenWithExpiry(claims.UID, static.GetSecret(), time.Hour)
	if err != nil {
		return nil, fmt.Errorf("生成 access token 失败: %w", err)
	}

	// Generate new refresh token (7 days expiry)
	newRefresh, err := utils.GenerateRefreshToken(claims.UID, static.GetRefreshSecret())
	if err != nil {
		return nil, fmt.Errorf("生成 refresh token 失败: %w", err)
	}

	return &TokenResponse{
		Token:        newToken,
		RefreshToken: newRefresh,
		ExpiresAt:    time.Now().Add(time.Hour).Unix(),
	}, nil
}
