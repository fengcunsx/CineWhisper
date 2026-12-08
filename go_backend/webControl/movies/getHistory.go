package movies

import (
	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"net/http"
	"strconv"
)

// 查看用户的历史评分
// 根据时间排序，支持分页
func GetHistory(c *gin.Context) {
	userID, exist := c.Get("user")
	if !exist {
		c.JSON(http.StatusBadRequest, gin.H{"error": "user not found"})
		return
	}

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

	rates, err := src.GetHistoryRate(userID.(uint), movies.DefaultDB, offset, limitInt)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	hasMore := len(rates) == limitInt
	c.JSON(http.StatusOK, gin.H{
		"page":    pageInt,
		"limit":   limitInt,
		"hasMore": hasMore,
		"data":    rates,
	})
}
