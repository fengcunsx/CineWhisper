package middleware

import (
	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"movieAGI/go_backend/static"
	"movieAGI/go_backend/utils"
	"net/http"
	"strings"
)

// auth 验证 middleware

func JWTAuth() gin.HandlerFunc {
	return func(c *gin.Context) {
		authHeader := c.Request.Header.Get("Authorization")
		if authHeader == "" {
			c.JSON(http.StatusUnauthorized, gin.H{"error": "Authorization header is empty"})
			c.Abort()
			return
		}

		parts := strings.SplitN(authHeader, " ", 2)
		if !(len(parts) == 2 && parts[0] == "Bearer") {
			c.JSON(http.StatusUnauthorized, gin.H{"error": "Authorization header is invalid"})
			c.Abort()
			return
		}
		secret := static.GetSecret()
		claims, err := utils.ValidateToken(parts[1], secret)
		if err != nil {
			c.JSON(http.StatusUnauthorized, gin.H{"error": err.Error()})
			c.Abort()
			return
		}
		id, err := src.GetUserID(claims.UID, movies.DefaultDB)
		if err != nil {
			c.JSON(http.StatusUnauthorized, gin.H{"error": "Authorization header is invalid，User name not exist,please login"})
			c.Redirect(302, "/login")
			return
		}
		c.Set("user", id)
		c.Next()
	}
}
