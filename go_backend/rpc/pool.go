package rpc

import (
	"context"
	"fmt"
	"log"
	"sync"
	"sync/atomic"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/connectivity"
	"google.golang.org/grpc/credentials/insecure"
	pb "movieAGI/go_backend/rpc/pb"
)

// PooledClient wraps a gRPC connection and client with health tracking
type PooledClient struct {
	conn    *grpc.ClientConn
	client  pb.AgentClient
	healthy atomic.Bool
	mu      sync.Mutex
}

// GRPCPool manages a pool of gRPC connections
type GRPCPool struct {
	address  string
	pool     []*PooledClient
	poolSize int
	idx      atomic.Int64
	mu       sync.RWMutex
	timeout  time.Duration
}

// NewGRPCPool creates a new gRPC connection pool
func NewGRPCPool(address string, poolSize int, timeoutSeconds int) (*GRPCPool, error) {
	pool := &GRPCPool{
		address:  address,
		poolSize: poolSize,
		timeout:  time.Duration(timeoutSeconds) * time.Second,
	}

	// Create initial connections
	for i := 0; i < poolSize; i++ {
		c, err := pool.newClient()
		if err != nil {
			log.Printf("Failed to create gRPC client %d: %v", i, err)
			continue
		}
		pool.pool = append(pool.pool, c)
	}

	if len(pool.pool) == 0 {
		return nil, fmt.Errorf("failed to create any gRPC client")
	}

	log.Printf("gRPC pool initialized with %d connections to %s", len(pool.pool), address)

	// Start health checker
	go pool.healthCheck()

	return pool, nil
}

func (p *GRPCPool) newClient() (*PooledClient, error) {
	conn, err := grpc.NewClient(
		p.address,
		grpc.WithTransportCredentials(insecure.NewCredentials()),
		grpc.WithConnectParams(grpc.ConnectParams{
			MinConnectTimeout: 5 * time.Second,
		}),
	)
	if err != nil {
		return nil, err
	}

	client := pb.NewAgentClient(conn)
	c := &PooledClient{
		conn:    conn,
		client:  client,
		healthy: atomic.Bool{},
	}
	c.healthy.Store(true)
	return c, nil
}

// GetClient returns a client from the pool (round-robin)
func (p *GRPCPool) GetClient() (pb.AgentClient, func()) {
	p.mu.RLock()
	defer p.mu.RUnlock()

	if len(p.pool) == 0 {
		return nil, func() {}
	}

	idx := int(p.idx.Add(1) % int64(len(p.pool)))
	client := p.pool[idx]

	return client.client, func() {
		// Release client back to pool - for future use with health checking
	}
}

// Chat makes a chat request using a client from the pool
// returns movies, response, themeID, error
func (p *GRPCPool) Chat(ctx context.Context, userID, sessionID, msg string) ([]int, string, int64, error) {
	client, release := p.GetClient()
	defer release()

	if client == nil {
		return nil, "", 0, fmt.Errorf("no available gRPC client")
	}

	cur_ctx, cancel := context.WithTimeout(ctx, p.timeout)
	defer cancel()

	request := &pb.ChatRequest{
		UserId:    userID,
		SessionId: sessionID,
		Message:   msg,
	}

	response, err := client.Chat(cur_ctx, request)
	if err != nil {
		return nil, "", 0, err
	}

	movies := make([]int, 0, len(response.RecommendMovies))
	for _, v := range response.RecommendMovies {
		movieID, err := strconvAtoi(v)
		if err == nil {
			movies = append(movies, movieID)
		}
	}

	return movies, response.Message, response.ThemeId, nil
}

// healthCheck periodically checks connection health and reconnects if needed
func (p *GRPCPool) healthCheck() {
	ticker := time.NewTicker(30 * time.Second)
	defer ticker.Stop()

	for range ticker.C {
		p.mu.RLock()
		for i, c := range p.pool {
			c.mu.Lock()
			state := c.conn.GetState()
			if state == connectivity.Shutdown || state == connectivity.TransientFailure {
				log.Printf("gRPC client %d unhealthy (state: %s), reconnecting...", i, state)
				c.healthy.Store(false)

				// Reconnect
				oldConn := c.conn
				newConn, err := grpc.NewClient(
					p.address,
					grpc.WithTransportCredentials(insecure.NewCredentials()),
					grpc.WithConnectParams(grpc.ConnectParams{
						MinConnectTimeout: 5 * time.Second,
					}),
				)
				if err != nil {
					log.Printf("Failed to reconnect client %d: %v", i, err)
					c.mu.Unlock()
					continue
				}
				c.conn = newConn
				c.client = pb.NewAgentClient(newConn)
				c.healthy.Store(true)

				if oldConn != nil {
					oldConn.Close()
				}
				log.Printf("gRPC client %d reconnected successfully", i)
			}
			c.mu.Unlock()
		}
		p.mu.RUnlock()
	}
}

// Close closes all connections in the pool
func (p *GRPCPool) Close() {
	p.mu.Lock()
	defer p.mu.Unlock()

	for _, c := range p.pool {
		if c.conn != nil {
			c.conn.Close()
		}
	}
	p.pool = nil
}

// strconvAtoi is a simple string to int conversion
func strconvAtoi(s string) (int, error) {
	var result int
	for _, c := range s {
		if c < '0' || c > '9' {
			return 0, fmt.Errorf("invalid number")
		}
		result = result*10 + int(c-'0')
	}
	return result, nil
}
