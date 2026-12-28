// Loopback-only CONNECT and TLS peer. Go's httptest owns all TLS test material.
package main

import (
	"bufio"
	"crypto/tls"
	"encoding/base64"
	"encoding/pem"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"time"
)

func main() {
	server := httptest.NewTLSServer(http.NotFoundHandler())
	defer server.Close()
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		panic(err)
	}
	defer listener.Close()
	fmt.Println(listener.Addr().(*net.TCPAddr).Port)
	pem.Encode(os.Stdout, &pem.Block{Type: "CERTIFICATE", Bytes: server.Certificate().Raw})
	for {
		conn, err := listener.Accept()
		if err != nil {
			return
		}
		go exchange(conn, server.TLS)
	}
}

func exchange(conn net.Conn, config *tls.Config) {
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(5 * time.Second))
	auth := base64.StdEncoding.EncodeToString([]byte("transist:" + strings.Repeat("a", 64)))
	expected := "CONNECT example.com:8443 HTTP/1.1\r\nHost: example.com:8443\r\nProxy-Authorization: Basic " + auth + "\r\n\r\n"
	frame := make([]byte, len(expected))
	if _, err := io.ReadFull(conn, frame); err != nil || string(frame) != expected {
		return
	}
	io.WriteString(conn, "HTTP/1.1 200 Connection Established\r\n\r\n")
	secure := tls.Server(conn, config)
	defer secure.Close()
	request, err := http.ReadRequest(bufio.NewReader(secure))
	if err != nil || secure.ConnectionState().ServerName != "example.com" ||
		request.Host != "example.com:8443" || request.Header.Get("Authorization") != "Bearer fixture" {
		return
	}
	for key, values := range request.Header {
		value := strings.Join(values, "")
		if strings.HasPrefix(key, "Proxy-") || strings.Contains(value, auth) || strings.Contains(value, strings.Repeat("a", 64)) {
			return
		}
	}
	io.Copy(io.Discard, request.Body)
	body := `{"fields":{"summary":"ok"},"key":"TEST-1"}`
	switch request.URL.Path {
	case "/jira/rest/api/3/attachment/content/10000", "/rest/api/3/attachment/content/10001":
		expectedQuery := "redirect=false"
		if strings.HasSuffix(request.URL.Path, "/10001") {
			expectedQuery = "keep=a%2Fb&redirect=false"
		}
		if request.Method != "GET" || request.URL.RawQuery != expectedQuery {
			return
		}
		body = "a\x00\xffb"
	case "/rest/api/3/attachment/content/10002":
		io.WriteString(secure, "HTTP/1.1 303 See Other\r\nLocation: /ok\r\nContent-Length: 0\r\n\r\n")
		return
	case "/v1/messages":
		body = `{"type":"message","role":"assistant","content":[{"type":"text","text":"ok"}],"model":"fixture","stop_reason":"end_turn","usage":{"input_tokens":1,"output_tokens":1}}`
	case "/v1/chat/completions":
		body = `{"choices":[{"message":{"role":"assistant","content":"ok"}}],"usage":{"prompt_tokens":1,"completion_tokens":1}}`
	case "/reflect":
		body = request.Header.Get("Authorization")
	case "/reflect/chat/completions":
		body = `{"choices":[{"message":{"role":"assistant","content":"Bearer fixture"}}]}`
	case "/redirect":
		io.WriteString(secure, "HTTP/1.1 302 Found\r\nLocation: /ok\r\nContent-Length: 0\r\n\r\n")
		return
	}
	fmt.Fprintf(secure, "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s", len(body), body)
}
