package main

import (
	"context"
	"fmt"
	"log"
	"movieAGI/go_backend/cache"
	"movieAGI/go_backend/rpc"
	"net/http"
	"net/http/httputil"
	"net/url"
	"time"

	"github.com/gin-contrib/cors"
	"github.com/gin-gonic/gin"

	"movieAGI/go_backend/config"
	"movieAGI/go_backend/middleware"
	"movieAGI/go_backend/models/agent"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/static"
	agentControl "movieAGI/go_backend/webControl/agent"
	moviesControl "movieAGI/go_backend/webControl/movies"
)

func main() {
	fmt.Println("Hello World")

	// Load configuration
	cfg, err := config.Load()
	if err != nil {
		log.Fatal("Failed to load config:", err)
		return
	}

	// Initialize static secrets
	static.InitSecrets(cfg.GetJWTSecret(), cfg.GetRefreshSecret())

	// Initialize file paths from config
	movies.InitFilePaths(cfg.DataPath)

	// init movie DB
	err = movies.ConnectDB(cfg.GetMoviesDSN())
	if err != nil {
		return
	}
	// init agent DB
	err = agent.ConnectDB(cfg.GetAgentDSN())
	if err != nil {
		return
	}

	// Initialize RPC client
	err = rpc.InitRPC(cfg.GRPCAddress, cfg.GRPCTimeoutSeconds)
	if err != nil {
		log.Printf("Warning: Failed to initialize RPC: %v", err)
	}

	// Initialize cache
	if err := cache.Init(cfg); err != nil {
		log.Printf("Warning: Failed to initialize cache: %v", err)
	}

	// Warmup cache
	if cache.Global != nil {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
		defer cancel()
		if err := cache.Global.WarmUp(ctx); err != nil {
			log.Printf("Warning: Cache warmup failed: %v", err)
		}
		// Start aggregator in background (使用独立 context，不受 warmup timeout 影响)
		cache.Global.StartAggregator(context.Background())
	}

	//err = movie.InitData()
	//if err != nil {
	//	fmt.Println(err)
	//	return
	//}

	g := gin.Default()
	g.Use(cors.New(cors.Config{
		AllowOrigins:     cfg.CORSOrigins,
		AllowMethods:     []string{"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"},
		AllowHeaders:     []string{"Origin", "Content-Type", "Authorization", "Accept"},
		ExposeHeaders:    []string{"Content-Length"},
		AllowCredentials: true,
		MaxAge:           12 * 3600, // 缓存 preflight 结果 12 小时
	}))

	// Local posters also work while the downloader adds files in the background.
	g.GET("/posters/:filename", moviesControl.LocalPoster)

	// API routes
	api := g.Group("/api")
	{
		apiAuth := api.Group("/auth")
		{
			apiAuth.POST("/login", moviesControl.Login)
			apiAuth.POST("/register", moviesControl.Register)
			apiAuth.POST("/refresh", moviesControl.RefreshToken)
		}
		apiMovie := api.Group("/movies")
		apiMovie.Use(middleware.JWTAuth())
		{
			apiMovie.GET(":id", moviesControl.MovieDetail)
			apiMovie.GET("top-rated", moviesControl.GetTopK)
			apiMovie.GET("popular", moviesControl.GetHotK)
			apiMovie.GET("recommendations", moviesControl.Home)
			apiMovie.GET("search", moviesControl.SearchMovies)
			apiMovie.GET("history", moviesControl.GetHistory)
			apiMovie.GET("my-rating", moviesControl.GetUserRating)
			apiMovie.POST("rate", moviesControl.CommitRating)
			apiMovie.POST("tag", moviesControl.AddTag)
			apiMovie.POST("comment", moviesControl.AddComment)
			apiMovie.GET("comments", moviesControl.GetComments)
		}
		apiChat := api.Group("/chat")
		apiChat.Use(middleware.JWTAuth())
		apiChat.Use(middleware.Timeout(300)) // 5 minute timeout for chat operations
		{
			apiChat.GET("/conversations", agentControl.Home)
			apiChat.GET("/conversations/:theme/messages", agentControl.GetSessionMsg)
			apiChat.POST("/conversations", agentControl.CreateTheme)
			apiChat.PUT("/conversations/:theme", agentControl.UpdateTheme)
			apiChat.POST("/send", agentControl.Chat)
		}
	}
	nextjsTarget, err := url.Parse("http://127.0.0.1:3000") // ← 改成你 next start 的实际端口
	if err != nil {
		log.Fatal("Next.js 地址无效:", err)
	}

	proxy := httputil.NewSingleHostReverseProxy(nextjsTarget)

	// 关键：让 Next.js 知道正确的 Host，避免 _next/ 路径 404
	proxy.Director = func(req *http.Request) {
		req.URL.Scheme = nextjsTarget.Scheme
		req.URL.Host = nextjsTarget.Host
		req.Host = nextjsTarget.Host // 这行必须有，否则 JS/CSS 加载失败

		// 如果生产环境用 HTTPS，可加这一行（可选）
		// req.Header.Set("X-Forwarded-Proto", "https")
	}

	// 所有非 /api/ 的请求 → 转发给 Next.js
	g.NoRoute(func(c *gin.Context) {
		path := c.Request.URL.Path
		// /api/* 由 Gin 处理，不要代理
		if len(path) >= 4 && path[:4] == "/api" {
			c.Next()
			return
		}

		// 代理到 Next.js，使用 defer recover 防止 panic
		defer func() {
			if r := recover(); r != nil {
				// 代理失败时返回 502
				c.JSON(502, gin.H{"error": "proxy error"})
			}
		}()
		proxy.ServeHTTP(c.Writer, c.Request)
	})

	// 启动 Gin
	log.Println("Gin 启动在 :9090，页面代理到 Next.js:3000，API 在 /api/*")

	// 启用 HTTPS 如果配置了 TLS 证书
	if cfg.TLSCert != "" && cfg.TLSKey != "" {
		log.Printf("启用 HTTPS，监听 :443，证书: %s", cfg.TLSCert)
		_ = g.RunTLS(":443", cfg.TLSCert, cfg.TLSKey)
	} else {
		_ = g.Run(":9090")
	}
}

// update theme 有错误
