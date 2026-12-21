#include "duet_json.hpp"

#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace duet {
namespace {

// 0-15 for a hex digit, -1 for anything else (the end of the text included).
int hex_digit(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

struct Reader {
  const char* p;

  void space() {
    while (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r') ++p;
  }
  bool take(char c) {
    space();
    if (*p != c) return false;
    ++p;
    return true;
  }
  void utf8(unsigned code, std::string& out) {
    if (code < 0x80) {
      out += static_cast<char>(code);
    } else if (code < 0x800) {
      out += static_cast<char>(0xC0 | code >> 6);
      out += static_cast<char>(0x80 | (code & 0x3F));
    } else {
      out += static_cast<char>(0xE0 | code >> 12);
      out += static_cast<char>(0x80 | (code >> 6 & 0x3F));
      out += static_cast<char>(0x80 | (code & 0x3F));
    }
  }
  bool string(std::string& out) {
    if (!take('"')) return false;
    out.clear();
    for (;;) {
      char c = *p++;
      if (c == '"') return true;
      if (c == '\0' || static_cast<unsigned char>(c) < 0x20) return false;
      if (c != '\\') {
        out += c;
        continue;
      }
      switch (char e = *p++) {
        case '"': case '\\': case '/': out += e; break;
        case 'b': out += '\b'; break;
        case 'f': out += '\f'; break;
        case 'n': out += '\n'; break;
        case 'r': out += '\r'; break;
        case 't': out += '\t'; break;
        case 'u': {  // four hex digits, read one at a time: never past the end
          unsigned code = 0;
          for (int i = 0; i < 4; ++i, ++p) {
            int digit = hex_digit(*p);
            if (digit < 0) return false;
            code = code * 16 + static_cast<unsigned>(digit);
          }
          if (code >= 0xD800 && code <= 0xDFFF) return false;  // surrogates: not supported
          utf8(code, out);
          break;
        }
        default: return false;
      }
    }
  }
  // Past one value of any kind: a string, an array or object (strings inside them read
  // as strings), or a number or literal.
  bool skip_value() {
    space();
    std::string ignored;
    if (*p == '"') return string(ignored);
    if (*p == '[' || *p == '{') {
      int depth = 0;
      do {
        if (*p == '"') {
          if (!string(ignored)) return false;
          continue;
        }
        if (*p == '\0') return false;
        depth += (*p == '[' || *p == '{') - (*p == ']' || *p == '}');
        ++p;
      } while (depth > 0);
      return true;
    }
    const char* start = p;
    while (*p && *p != ',' && *p != '}' && *p != ']') ++p;
    return p != start;
  }
  bool number(double& out) {
    space();
    if (*p != '-' && (*p < '0' || *p > '9')) return false;  // strtod would take inf, 0x..
    char* end = nullptr;
    out = std::strtod(p, &end);
    p = end;
    return true;
  }
  bool word(const char* w) {
    size_t n = std::strlen(w);
    if (std::strncmp(p, w, n) != 0) return false;
    p += n;
    return true;
  }
  // One value, into the map of its kind.
  bool value(const std::string& key, JsonObject& out) {
    space();
    if (*p == '[') return list(out.lists[key]);
    if (*p == '"') return string(out.strings[key]);
    for (bool flag : {true, false})
      if (word(flag ? "true" : "false")) {
        out.flags[key] = flag;
        return true;
      }
    return number(out.numbers[key]);
  }
  bool list(std::vector<std::string>& out) {
    if (!take('[')) return false;
    out.clear();
    if (take(']')) return true;
    do {
      out.emplace_back();
      if (!string(out.back())) return false;
    } while (take(','));
    return take(']');
  }
};

}  // namespace

bool read_object(const char* json, JsonObject& out) {
  out = JsonObject{};
  Reader r{json};
  if (!r.take('{')) return false;
  if (!r.take('}')) {
    do {
      std::string key;
      if (!r.string(key) || !r.take(':')) return false;
      if (!r.value(key, out)) return false;
    } while (r.take(','));
    if (!r.take('}')) return false;
  }
  r.space();
  return *r.p == '\0';
}

const char* find_key(const char* json, const char* key) {
  Reader r{json};
  if (!r.take('{') || r.take('}')) return nullptr;
  std::string name;
  do {
    if (!r.string(name) || !r.take(':')) return nullptr;
    r.space();
    if (name == key) return r.p;
    if (!r.skip_value()) return nullptr;
  } while (r.take(','));
  return nullptr;
}

bool string_field(const char* json, const char* key, std::string& out) {
  const char* at = find_key(json, key);
  if (at == nullptr) return false;
  Reader r{at};
  return r.string(out);
}

std::string json_string(const std::string& text) {
  std::string out = "\"";
  for (char c : text) {
    if (c == '"' || c == '\\') {
      out += '\\';
      out += c;
    } else if (static_cast<unsigned char>(c) < 0x20) {
      char esc[8];
      std::snprintf(esc, sizeof esc, "\\u%04x", static_cast<unsigned>(c));
      out += esc;
    } else {
      out += c;
    }
  }
  return out + "\"";
}

}  // namespace duet
