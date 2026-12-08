package movies

import (
	"fmt"
	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"net/http"
	"strconv"
	"time"
)

// 用户添加自定义标签给电影
func AddTag(c *gin.Context) {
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

	tagStr := c.PostForm("tag")
	if tagStr == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "tag cannot be empty"})
		return
	}

	tag := src.Tag{
		UserID:  userID.(uint),
		MovieID: uint(movieID),
		Tag:     tagStr,
		Time:    time.Now(),
	}

	exist, err = src.TagExist(tag, movies.DefaultDB)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	if exist {
		c.JSON(http.StatusBadRequest, gin.H{"error": fmt.Sprintf("tag '%s' already exists", tagStr)})
		return
	}

	err = src.AddTag(tag, movies.DefaultDB)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	c.JSON(http.StatusOK, gin.H{"message": "tag added successfully"})
}
