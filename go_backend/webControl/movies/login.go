package movies

import (
	"errors"
	"github.com/gin-gonic/gin"
	"gorm.io/gorm"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"movieAGI/go_backend/static"
	"movieAGI/go_backend/utils"
	"net/http"
)

type LoginRequest struct {
	Name     string `json:"username" binding:"required,max=20" `
	Password string `json:"password" binding:"required,max=100"`
}

type RegisterRequest struct {
	Name     string `json:"username" binding:"required,max=20" `
	Password string `json:"password" binding:"required,max=100"`
	Email    string `json:"email" binding:"required,max=100"`
}
type User struct {
	ID       int    `json:"id"`
	Username string `json:"username"`
	Email    string `json:"email"`
}

// 登录
func Login(c *gin.Context) {
	// 从json当中得到id
	// 初始版本没有用户和密码，仅仅只有id。

	// 解析id
	var loginRequest LoginRequest
	err := c.ShouldBindBodyWithJSON(&loginRequest)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "登录失败" + err.Error()})
		return
	}

	// 查看是否存在
	tx := movies.DefaultDB.Begin()
	id, name, email, err := src.LogIN(loginRequest.Name, loginRequest.Password, tx)
	if err != nil || id == 0 {
		tx.Rollback()
		c.JSON(http.StatusBadRequest, gin.H{"error": "用户不存在"})
		return
	}
	tx.Commit()

	// 存在，success
	//c.JSON(http.StatusOK, gin.H{"text": "欢迎您，尊贵的用户\t" + loginRequest.Name})

	// jwt - generate both access and refresh tokens
	secret := static.GetSecret()
	refreshSecret := static.GetRefreshSecret()

	token, err := utils.GenerateToken(loginRequest.Name, secret)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "生成令牌失败" + err.Error()})
		return
	}

	refreshToken, err := utils.GenerateRefreshToken(loginRequest.Name, refreshSecret)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "生成刷新令牌失败" + err.Error()})
		return
	}

	c.JSON(http.StatusOK, gin.H{
		"token":         token,
		"refresh_token": refreshToken,
		"user": User{
			ID:       int(id),
			Username: name,
			Email:    email,
		},
	})
}

// 注册用户
func Register(c *gin.Context) {
	var registerRequest RegisterRequest
	err := c.ShouldBindBodyWithJSON(&registerRequest)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "注册解析失败" + err.Error()})
		return
	}

	// 查看是否存在？
	tx := movies.DefaultDB.Begin()
	var existingUser src.User
	result := tx.Where("name = ?", registerRequest.Name).First(&existingUser)
	if result.Error == nil {
		// 用户已存在
		tx.Rollback()
		c.JSON(http.StatusBadRequest, gin.H{"error": "用户已存在"})
		return
	}
	if !errors.Is(result.Error, gorm.ErrRecordNotFound) {
		// 其他数据库错误
		tx.Rollback()
		c.JSON(http.StatusBadRequest, gin.H{"error": "查询用户失败"})
		return
	}

	// 不存在就,注册
	id, err := src.RegisterUser(registerRequest.Name, registerRequest.Password, registerRequest.Email, tx, c.Request.Context())
	if err != nil {
		tx.Rollback()
		c.JSON(http.StatusBadRequest, gin.H{"error": "注册失败" + err.Error()})
		return
	}
	tx.Commit()
	user := User{ID: int(id), Username: registerRequest.Name, Email: registerRequest.Email}
	secret := static.GetSecret()
	refreshSecret := static.GetRefreshSecret()

	token, err := utils.GenerateToken(registerRequest.Name, secret)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "生成令牌失败" + err.Error()})
		return
	}

	refreshToken, err := utils.GenerateRefreshToken(registerRequest.Name, refreshSecret)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "生成刷新令牌失败" + err.Error()})
		return
	}

	c.JSON(http.StatusOK, gin.H{
		"token":         token,
		"refresh_token": refreshToken,
		"user":          user,
	})
}

// RefreshToken handles token refresh requests
func RefreshToken(c *gin.Context) {
	var req struct {
		RefreshToken string `json:"refresh_token" binding:"required"`
	}
	if err := c.ShouldBindBodyWithJSON(&req); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "refresh_token is required"})
		return
	}

	response, err := movies.RefreshToken(req.RefreshToken)
	if err != nil {
		c.JSON(http.StatusUnauthorized, gin.H{"error": err.Error()})
		return
	}

	c.JSON(http.StatusOK, response)
}
