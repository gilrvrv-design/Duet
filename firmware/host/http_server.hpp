// A small HTTP/1.1 server for the native device: one request per connection, answered
// and closed, on the same select() loop as the serial link. Enough for the web app and
// its tests; the ESP32 uses its own web server over the same duet::Panel.
#pragma once
#include <netinet/in.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <string>

// The value of `name` in a query string ("a=1&title=Rain%20on"), decoded; "" if absent.
inline std::string query_param(const std::string& query, const std::string& name) {
  size_t at = 0;
  while (at <= query.size()) {
    size_t end = query.find('&', at);
    if (end == std::string::npos) end = query.size();
    std::string pair = query.substr(at, end - at);
    if (pair.rfind(name + "=", 0) == 0) {
      std::string raw = pair.substr(name.size() + 1), value;
      for (size_t i = 0; i < raw.size(); ++i) {
        if (raw[i] == '%' && i + 2 < raw.size() && std::isxdigit(raw[i + 1]) &&
            std::isxdigit(raw[i + 2])) {
          value += static_cast<char>(std::stoi(raw.substr(i + 1, 2), nullptr, 16));
          i += 2;
        } else {
          value += raw[i] == '+' ? ' ' : raw[i];
        }
      }
      return value;
    }
    at = end + 1;
  }
  return "";
}

struct HttpReply {
  int status;
  std::string type;  // Content-Type
  std::string body;
  bool gzip = false;  // the body is gzip-compressed
};

// A socket listening on 127.0.0.1 at ``port`` (0 picks a free one), and that port.
// Exits on failure: the native device cannot run without it.
struct Listener {
  int fd;
  int port;
};

inline Listener listen_loopback(int port, int backlog, const char* who) {
  int fd = socket(AF_INET, SOCK_STREAM, 0);
  int yes = 1;
  setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof yes);
  sockaddr_in addr{};
  addr.sin_family = AF_INET;
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  addr.sin_port = htons(static_cast<uint16_t>(port));
  if (bind(fd, reinterpret_cast<sockaddr*>(&addr), sizeof addr) || listen(fd, backlog)) {
    std::perror(who);
    std::exit(1);
  }
  socklen_t len = sizeof addr;
  getsockname(fd, reinterpret_cast<sockaddr*>(&addr), &len);
  return {fd, ntohs(addr.sin_port)};
}

class HttpServer {
 public:
  using Headers = std::map<std::string, std::string>;  // names in lower case
  using Handler = std::function<HttpReply(const std::string& method, const std::string& path,
                                          const std::string& query, const Headers& headers,
                                          const std::string& body)>;

  explicit HttpServer(Handler handler) : handler_(std::move(handler)) {}

  int listen_on(int port) {  // returns the port (port 0 picks a free one)
    Listener l = listen_loopback(port, 8, "duet_device http");
    fd_ = l.fd;
    return l.port;
  }

  int watch(fd_set& fds) const {  // the highest fd added
    FD_SET(fd_, &fds);
    int top = fd_;
    for (auto& [fd, _] : pending_) {
      FD_SET(fd, &fds);
      top = std::max(top, fd);
    }
    return top;
  }

  void serve(const fd_set& fds) {
    if (FD_ISSET(fd_, &fds)) pending_[accept(fd_, nullptr, nullptr)];
    for (auto it = pending_.begin(); it != pending_.end();) {
      if (FD_ISSET(it->first, &fds) && read_from(it->first, it->second)) {
        close(it->first);
        it = pending_.erase(it);
      } else {
        ++it;
      }
    }
  }

 private:
  static constexpr size_t kMaxRequest = 1 << 20;  // a song file of 4000 long lines

  // Reads what has arrived; true when the connection is done with (answered or dropped).
  bool read_from(int fd, std::string& request) {
    char buf[1024];
    ssize_t n = recv(fd, buf, sizeof buf, 0);
    if (n <= 0) return true;
    request.append(buf, static_cast<size_t>(n));
    if (request.size() > kMaxRequest) {
      answer(fd, {413, "text/plain", "too large"});
      return true;
    }
    size_t head_end = request.find("\r\n\r\n");
    if (head_end == std::string::npos) return false;
    std::string head = request.substr(0, head_end);
    size_t body_size = content_length(head);
    if (request.size() < head_end + 4 + body_size) return false;  // more of the body to come
    char method[16], target[1024];
    if (std::sscanf(request.c_str(), "%15s %1023s", method, target) != 2) {
      answer(fd, {400, "text/plain", "bad request"});
      return true;
    }
    std::string path = target;
    size_t mark = path.find('?');
    std::string query = mark == std::string::npos ? "" : path.substr(mark + 1);
    path = path.substr(0, mark);
    answer(fd, handler_(method, path, query, headers(head),
                        request.substr(head_end + 4, body_size)));
    return true;
  }

  // The header lines after the request line, by lower-case name.
  static Headers headers(const std::string& head) {
    Headers found;
    size_t at = head.find("\r\n");
    while (at != std::string::npos) {
      size_t start = at + 2, end = head.find("\r\n", start);
      std::string line = head.substr(start, end == std::string::npos ? end : end - start);
      size_t colon = line.find(':');
      if (colon != std::string::npos) {
        std::string name = line.substr(0, colon);
        for (char& c : name) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
        size_t value = line.find_first_not_of(' ', colon + 1);
        found[name] = value == std::string::npos ? "" : line.substr(value);
      }
      at = end;
    }
    return found;
  }

  static size_t content_length(std::string head) {
    for (char& c : head) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    size_t at = head.find("\r\ncontent-length:");
    return at == std::string::npos ? 0 : std::strtoul(head.c_str() + at + 17, nullptr, 10);
  }

  static void answer(int fd, const HttpReply& reply) {
    std::string head = "HTTP/1.1 " + std::to_string(reply.status) + " " + reason(reply.status) +
                       "\r\nContent-Type: " + reply.type +
                       "\r\nContent-Length: " + std::to_string(reply.body.size()) +
                       (reply.gzip ? "\r\nContent-Encoding: gzip" : "") +
                       "\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n";
    std::string out = head + reply.body;
    for (size_t sent = 0; sent < out.size();) {
      ssize_t n = send(fd, out.data() + sent, out.size() - sent, 0);
      if (n <= 0) return;
      sent += static_cast<size_t>(n);
    }
  }

  static const char* reason(int status) {
    switch (status) {
      case 200: return "OK";
      case 400: return "Bad Request";
      case 404: return "Not Found";
      case 403: return "Forbidden";
      case 405: return "Method Not Allowed";
      case 409: return "Conflict";
      case 413: return "Content Too Large";
      case 422: return "Unprocessable Content";
      case 429: return "Too Many Requests";
      case 500: return "Internal Server Error";
      case 507: return "Insufficient Storage";
      default: return "Error";
    }
  }

  Handler handler_;
  int fd_ = -1;
  std::map<int, std::string> pending_;
};
