package rpc

import (
	"context"
	"fmt"
	"log"
	"sync"
	"time"
)

const defaultPoolSize = 10

var (
	rpcAddress string
	rpcTimeout time.Duration
	pool       *GRPCPool
	once       sync.Once
)

// InitRPC initializes the RPC connection pool with the given address and timeout
func InitRPC(address string, timeoutSeconds int) error {
	var err error
	once.Do(func() {
		rpcAddress = address
		rpcTimeout = time.Duration(timeoutSeconds) * time.Second
		pool, err = NewGRPCPool(address, defaultPoolSize, timeoutSeconds)
		if err != nil {
			log.Printf("Failed to initialize gRPC pool: %v", err)
			return
		}
		log.Printf("gRPC pool initialized with %d connections", defaultPoolSize)
	})
	return err
}

// MovieAgent makes an RPC call using the connection pool
// context为父上下文
// returns movies, response, themeID, error
func MovieAgent(user_id, session_id, msg string, ctx context.Context) ([]int, string, int64, error) {
	if pool == nil {
		return nil, "", 0, fmt.Errorf("RPC pool not initialized")
	}
	return pool.Chat(ctx, user_id, session_id, msg)
}

// CloseRPC closes the RPC connection pool
func CloseRPC() {
	if pool != nil {
		pool.Close()
	}
}
