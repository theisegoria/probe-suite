// Reference solution for mt-01: a torus built from the vertex index.
//
// Closed form throughout. The vertex index is taken apart with arithmetic
// into a quad and a corner, the point and its normal come straight from the
// two angles, the camera is three dot products and a divide, and the
// lighting is done per pixel from the interpolated normal.

#include <metal_stdlib>
using namespace metal;

struct Uniforms {
    float2 resolution;
    packed_float3 light;
};

struct VertexOut {
    float4 position [[position]];
    float3 normal;
};

constant int NU = 48;
constant int NV = 24;
constant float MAJOR = 2.0;
constant float MINOR = 0.6;
constant float TAU = 6.283185307179586;

vertex VertexOut vertex_main(uint vid [[vertex_id]],
                             constant Uniforms &uniforms [[buffer(0)]]) {
    const int quad = int(vid) / 6;
    const int corner = int(vid) % 6;
    // Two triangles per quad: (0,0) (1,0) (1,1) and (0,0) (1,1) (0,1).
    const int di = (corner == 1 || corner == 2 || corner == 4) ? 1 : 0;
    const int dj = (corner == 2 || corner == 4 || corner == 5) ? 1 : 0;
    const int i = quad / NV + di;
    const int j = quad % NV + dj;

    const float u = TAU * float(i) / float(NU);
    const float v = TAU * float(j) / float(NV);
    const float3 radial = float3(cos(u), 0.0, sin(u));
    const float3 normal = radial * cos(v) + float3(0.0, 1.0, 0.0) * sin(v);
    const float3 world = radial * MAJOR + normal * MINOR;

    // Camera at (0, 5, 6) looking at the origin, +y up.
    const float3 eye = float3(0.0, 5.0, 6.0);
    const float3 forward = normalize(-eye);
    const float3 right = normalize(cross(forward, float3(0.0, 1.0, 0.0)));
    const float3 up = cross(right, forward);
    const float3 rel = world - eye;
    const float3 view = float3(dot(right, rel), dot(up, rel), dot(forward, rel));

    // 45 degrees of vertical field of view, depth 0 at the near plane and 1
    // at the far plane, which is the range Metal clips to.
    const float focal = 1.0 / tan(0.5 * 45.0 * TAU / 360.0);
    const float aspect = uniforms.resolution.x / uniforms.resolution.y;
    const float near = 0.1;
    const float far = 50.0;

    VertexOut out;
    out.position = float4(view.x * focal / aspect,
                          view.y * focal,
                          (view.z - near) * far / (far - near),
                          view.z);
    out.normal = normal;
    return out;
}

fragment float4 fragment_main(VertexOut in [[stage_in]],
                              constant Uniforms &uniforms [[buffer(0)]]) {
    const float3 n = normalize(in.normal);
    const float3 l = normalize(float3(uniforms.light));
    const float lam = max(dot(n, l), 0.0);
    const float shade = 0.2 + 0.8 * lam;
    return float4(float3(0.92, 0.88, 0.80) * shade, 1.0);
}
