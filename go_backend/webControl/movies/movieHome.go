package movies

import (
	"context"
	"errors"
	"fmt"
	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"net/http"
	"strconv"
	"time"
)

// 返回电影主页
func Home(c *gin.Context) {
	user_id, exist := c.Get("user")
	ctx, cancel := context.WithTimeoutCause(c.Request.Context(), time.Second*60*2, errors.New("获取主页面的电影超时"))
	defer cancel()
	if !exist {
		c.JSON(http.StatusBadRequest, gin.H{"error": fmt.Errorf("获取用户信息失败: %v", user_id).Error()})
		return
	}

	// 解析分页参数
	page := c.DefaultQuery("page", "0")
	pageInt, _ := strconv.Atoi(page)
	if pageInt < 0 {
		pageInt = 0
	}
	limit := c.DefaultQuery("limit", "10")
	limitInt, _ := strconv.Atoi(limit)
	if limitInt <= 0 {
		limitInt = 10
	}
	offset := pageInt * limitInt

	userID := user_id.(uint)

	interested, err := src.MaybeInterested(limitInt, offset, uint(userID), movies.DefaultDB, ctx)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	if interested == nil || len(interested) == 0 {
		interested, _ = src.ColdStart(limitInt, offset, movies.DefaultDB, ctx)
	}
	infos, err := src.MovieInfoBatch(interested, movies.DefaultDB, ctx)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "获取电影详情失败" + err.Error()})
	}

	// hasMore: 返回数量等于 limit 说明可能有更多数据
	hasMore := len(infos) == limitInt
	c.JSON(http.StatusOK, gin.H{
		"page":    pageInt,
		"limit":   limitInt,
		"hasMore": hasMore,
		"movies":  infos,
	})
}
