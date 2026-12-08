package utils

import (
	"errors"
	"fmt"
	"github.com/golang-jwt/jwt/v5"
	"time"
)

//这里是一个实现jwt的

type UserClaims struct {
	UID                  string `json:"uid"`
	jwt.RegisteredClaims        //这个实现了jwt接口的一些方法，直接包含就可以
}

// GenerateToken 生成token (默认7小时过期)
func GenerateToken(uid string, secret []byte) (string, error) {
	return GenerateTokenWithExpiry(uid, secret, time.Hour*7)
}

// GenerateTokenWithExpiry 生成带过期时间的token
func GenerateTokenWithExpiry(uid string, secret []byte, expiry time.Duration) (string, error) {
	claims := UserClaims{
		UID: uid,
		RegisteredClaims: jwt.RegisteredClaims{
			Issuer:    "movieRec",
			ExpiresAt: jwt.NewNumericDate(time.Now().Add(expiry)),
			IssuedAt:  jwt.NewNumericDate(time.Now()),
			NotBefore: jwt.NewNumericDate(time.Now()),
		},
	}
	token := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	return token.SignedString(secret)
}

// GenerateRefreshToken 生成刷新令牌 (默认7天过期)
func GenerateRefreshToken(uid string, secret []byte) (string, error) {
	return GenerateTokenWithExpiry(uid, secret, time.Hour*24*7)
}

// ValidateToken 验证token
func ValidateToken(tokenString string, secret []byte) (*UserClaims, error) {
	parse := jwt.NewParser(
		jwt.WithLeeway(10*time.Second),
		jwt.WithIssuer("movieRec"),
		jwt.WithValidMethods([]string{"HS256"}),
	)
	token, err := parse.ParseWithClaims(tokenString, &UserClaims{}, func(token *jwt.Token) (interface{}, error) {
		// 这个函数用来返回密钥
		method, ok := token.Method.(*jwt.SigningMethodHMAC)
		if !ok || method != jwt.SigningMethodHS256 {
			return nil, fmt.Errorf("Unexpected signing method: %v", token.Header["alg"])
		}
		return secret, nil
	})
	if err != nil {
		// 可以细化错误提示（生产环境建议不要把具体错误全返回给前端）
		if errors.Is(err, jwt.ErrTokenExpired) {
			return nil, fmt.Errorf("token 已过期")
		}
		if errors.Is(err, jwt.ErrTokenSignatureInvalid) {
			return nil, fmt.Errorf("签名无效")
		}
		return nil, fmt.Errorf("token 无效: %w", err)
	}

	// 4. 最终检查 Valid（虽然 ParseWithClaims 已经校验过，但习惯性检查）
	if !token.Valid {
		return nil, fmt.Errorf("token 验证失败")
	}

	// 5. 类型断言，取出 claims
	claims, ok := token.Claims.(*UserClaims)
	if !ok {
		return nil, fmt.Errorf("claims 类型错误")
	}

	return claims, nil
}
