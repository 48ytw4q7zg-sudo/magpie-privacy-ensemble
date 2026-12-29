# Magpie / pf-serve Protocol Notes

The bridge follows Magpie's external privacy-model helper protocol. The authoritative implementation and current contract are maintained by Magpie; check the upstream documentation and source before changing this document:

- https://usemagpie.ai/docs/zh/plugins
- https://github.com/yetone/magpie/blob/main/internal/pii/serve.go
- https://github.com/yetone/magpie/blob/main/internal/pii/external.go

All integers are unsigned 32-bit little-endian unless stated otherwise. All offsets and text lengths are UTF-8 byte-based.

## Startup

The helper writes exactly one newline-terminated JSON object to stdout after its bootstrap model has loaded. The object includes the device, GPU flag and load time fields expected by Magpie. The bridge writes no banner or diagnostic output to stdout.

## Request frame

For each request:

1. A u32 text count.
2. For every text:
   - a u32 byte length;
   - exactly that many UTF-8 bytes.

## Successful response

1. A u32 status value of 0.
2. For every input text, in the same order:
   - a u32 span count;
   - for every span:
     - u32 start byte offset;
     - u32 end byte offset;
     - f32 confidence score;
     - u8 UTF-8 label byte length;
     - label bytes.

The bridge returns one span list for every input text, including texts with no matches.

## Error response

A u32 status value of 1, followed by a u32 error-message byte length and that many UTF-8 bytes. Error messages are bounded and must not contain the input text.

## Operational rules

- stdout is protocol-only; logs belong on stderr.
- Clean EOF before a new request header means the host has closed the stream.
- A partial header or payload is a truncated request and must not be interpreted as a complete request.
- Request counts, lengths, output span counts, score values, labels and offsets are bounded or validated.
- The PrivacyFilter subprocess uses the same framed protocol for one text at a time.
