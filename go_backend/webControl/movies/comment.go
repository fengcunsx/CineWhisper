package movies

import (
	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"net/http"
	"strconv"
	"time"
)

// 添加评论
func AddComment(c *gin.Context) {
	userID, exist := c.Get("user")
	if !exist {
		c.JSON(http.StatusBadRequest, gin.H{"error": "user not found"})
		return
	}

	movieIDStr := c.PostForm("movieId")
	movieID, err := strconv.ParseUint(movieIDStr, 10, 64)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid movie id"})
		return
	}

	content := c.PostForm("content")
	if content == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "content cannot be empty"})
		return
	}

	comment := src.Comment{
		UserID:  userID.(uint),
		MovieID: uint(movieID),
		Content: content,
		Time:    time.Now(),
	}

	err = src.AddComment(&comment, movies.DefaultDB)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	c.JSON(http.StatusOK, gin.H{"message": "comment added successfully"})
}

// 获取电影的评论列表
func GetComments(c *gin.Context) {
	movieIDStr := c.Query("movieId")
	movieID, err := strconv.ParseUint(movieIDStr, 10, 64)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid movie id"})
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

	comments, err := src.GetComments(uint(movieID), movies.DefaultDB, offset, limitInt)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	total, _ := src.GetCommentCount(uint(movieID), movies.DefaultDB)
	hasMore := int64(offset+limitInt) < total

	c.JSON(http.StatusOK, gin.H{
		"page":    pageInt,
		"limit":   limitInt,
		"total":   total,
		"hasMore": hasMore,
		"data":    comments,
	})
}
