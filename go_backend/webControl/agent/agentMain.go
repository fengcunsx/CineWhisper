package agent

import (
	"context"
	"fmt"
	"log"
	"movieAGI/go_backend/cache"
	"movieAGI/go_backend/models/agent"
	"movieAGI/go_backend/models/agent/src"
	"movieAGI/go_backend/models/movies"
	moviesrc "movieAGI/go_backend/models/movies/src"
	"movieAGI/go_backend/rpc"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/gin-gonic/gin/binding"
)

// 一次对话请求
type dialogue struct {
	Theme string `json:"theme" binding:"required,max=20" `
	Msg   string `json:"message"`
}

// Home agent的对话界面,返回当前用户的全部session theme name
func Home(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), time.Second*60)
	defer cancel()
	uid, exist := c.Get("user")
	if !exist {
		c.JSON(http.StatusUnauthorized, gin.H{"error": "请先登录"})
		return
	}
	log.Printf("[DEBUG] Home: user_id=%v (%T), formatted=%s", uid, uid, fmt.Sprintf("%d", uid.(uint)))
	themes, err := src.GetThemes(fmt.Sprintf("%d", uid.(uint)), agent.DefaultDB, ctx)
	if err != nil {
		return
	}
	c.JSON(http.StatusOK, themes)
}

// 获取一个会话的全部消息
func GetSessionMsg(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), time.Second*10)
	defer cancel()
	themeIDStr := c.Param("theme")
	if themeIDStr == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "请求页面不存在"})
		return
	}
	parseUint, err := strconv.ParseUint(themeIDStr, 10, 64)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "解析theme失败"})
		return
	}
	history, err := src.GetSessionHistory(uint(parseUint), agent.DefaultDB, ctx)
	if err != nil {
		c.JSON(http.StatusExpectationFailed, gin.H{"error": err.Error()})
		return
	}
	c.JSON(http.StatusOK, history)
}

// 对话一次
func Chat(c *gin.Context) {
	d := dialogue{}
	err := c.ShouldBindBodyWithJSON(&d)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "请求有误"})
		return
	}

	var userID string
	var sessionID int
	var themeID uint

	// 如果 theme 以 "temp-" 开头，说明是新建会话的占位符，需要先创建真实的 theme
	if strings.HasPrefix(d.Theme, "temp-") {
		userIDRaw, _ := c.Get("user")
		userID = fmt.Sprintf("%d", userIDRaw.(uint))
		sessionID = -1
		themeID = 0
	} else {
		var err error
		userID, sessionID, themeID, err = src.GetSessionInfo(d.Theme, agent.DefaultDB, c.Request.Context())
		if err != nil {
			c.JSON(http.StatusBadRequest, gin.H{"error": "theme 请求有误"})
			return
		}
	}

	// 如果 session_id == -1，说明是占位 theme，需要分配真实 session
	if sessionID == -1 {
		// 分配新的 session_id
		var newSessionID int
		var err error

		// 优先使用 Redis 分配（原子操作，更快）
		if cache.Global != nil {
			redisID, redisErr := cache.Global.Session().Alloc(c.Request.Context(), userID)
			if redisErr == nil {
				newSessionID = int(redisID)
			} else {
				err = redisErr
			}
		}

		// Redis 不可用时降级到 PG
		if err != nil || cache.Global == nil {
			newSessionID, err = src.AllocateSessionID(userID, agent.DefaultDB, c.Request.Context())
			if err != nil {
				c.JSON(http.StatusInternalServerError, gin.H{"error": "分配 session 失败"})
				return
			}
		}
		sessionID = newSessionID
	}

	movieIDs, response, pythonThemeID, err := rpc.MovieAgent(userID, strconv.Itoa(sessionID), d.Msg, c.Request.Context())
	if err != nil {
		c.JSON(http.StatusExpectationFailed, gin.H{"error": "rpc请求失败" + err.Error()})
		return
	}

	// 如果 Python 返回了真实的 theme_id（>=1），用 Python 的
	// 如果 Python 返回 -1（无新 theme），用 Go placeholder 的 themeID
	log.Printf("[DEBUG] Chat: themeID=%d, pythonThemeID=%d", themeID, pythonThemeID)
	finalThemeID := themeID
	if pythonThemeID > 0 {
		finalThemeID = uint(pythonThemeID)
	}
	log.Printf("[DEBUG] Chat: finalThemeID=%d", finalThemeID)

	// 如果有推荐电影，查询电影详情
	var movieInfos []moviesrc.MovieInfoStruct
	if len(movieIDs) > 0 {
		movieInfos, err = moviesrc.MovieInfoBatch(movieIDs, movies.DefaultDB, c.Request.Context())
		if err != nil {
			log.Printf("[WARN] Failed to fetch movie details: %v", err)
			// 不阻塞，返回空 movies
			movieInfos = nil
		}
	}

	// 返回给前端，包含 themeID 和 movies（用于前端更新）
	msg := src.ChatMessage{
		ID:        time.Now().String(),
		Role:      "AI",
		Content:   response,
		Timestamp: time.Now().String(),
		ThemeID:   finalThemeID,
		Movies:    movieInfos,
	}
	c.JSON(http.StatusOK, msg)
}

type createThemeRequest struct {
	Title string `json:"title"`
}

func CreateTheme(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), time.Second*10)
	defer cancel()
	req := createThemeRequest{}
	err := c.ShouldBindBodyWith(&req, binding.JSON)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "创建会话请求有误"})
		return
	}
	userid, _ := c.Get("user")
	conversation, err := src.CreateTheme(req.Title, fmt.Sprintf("%v", userid.(uint)), agent.DefaultDB, ctx)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": fmt.Errorf("create theme error :%v", err.Error()).Error()})
		return
	}
	c.JSON(http.StatusOK, conversation)
}

type updateThemeRequest struct {
	Title string `json:"title"`
}

func UpdateTheme(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), time.Second*10)
	defer cancel()
	themeIDStr := c.Param("theme")
	if themeIDStr == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "theme id is required"})
		return
	}
	themeID, err := strconv.ParseUint(themeIDStr, 10, 64)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid theme id"})
		return
	}
	req := updateThemeRequest{}
	if err := c.ShouldBindBodyWithJSON(&req); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid request"})
		return
	}
	if err := src.UpdateTheme(uint(themeID), req.Title, agent.DefaultDB, ctx); err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	c.JSON(http.StatusOK, gin.H{"message": "updated"})
}
