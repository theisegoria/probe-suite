// Second reference for mt-01, written to share as little as possible with
// the first.
//
// The quads run ring major instead of tube major and are cut along the
// other diagonal, with the corners read from a table. The tube is a circle
// carried round the y axis, and the normal is the point minus the centre of
// its ring instead of a closed form. The camera is a pair of matrices. The
// buffer is read as plain floats, with no structure declared at all, and
// the lighting is done per vertex.

#include <metal_stdlib>
using namespace metal;

struct Varyings {
    float4 clip [[position]];
    float brightness;
};

constant int RINGS = 48;
constant int SIDES = 24;

// (ring, side) offsets for the six corners of a quad:
// (0,0) (1,0) (0,1) and (1,0) (1,1) (0,1).
constant int RING_STEP[6] = {0, 1, 0, 1, 1, 0};
constant int SIDE_STEP[6] = {0, 0, 1, 0, 1, 1};

static float4x4 look_at(float3 eye, float3 target, float3 up) {
    const float3 f = normalize(target - eye);
    const float3 s = normalize(cross(f, up));
    const float3 t = cross(s, f);
    return float4x4(float4(s.x, t.x, f.x, 0.0),
                    float4(s.y, t.y, f.y, 0.0),
                    float4(s.z, t.z, f.z, 0.0),
                    float4(-dot(s, eye), -dot(t, eye), -dot(f, eye), 1.0));
}

static float4x4 perspective(float fovy, float aspect, float near, float far) {
    const float k = 1.0 / tan(0.5 * fovy);
    return float4x4(float4(k / aspect, 0.0, 0.0, 0.0),
                    float4(0.0, k, 0.0, 0.0),
                    float4(0.0, 0.0, far / (far - near), 1.0),
                    float4(0.0, 0.0, -near * far / (far - near), 0.0));
}

vertex Varyings vertex_main(uint index [[vertex_id]],
                            const device float *data [[buffer(0)]]) {
    const uint quad = index / 6u;
    const uint corner = index % 6u;
    const uint ring = quad % uint(RINGS) + uint(RING_STEP[corner]);
    const uint side = quad / uint(RINGS) + uint(SIDE_STEP[corner]);

    const float around = 2.0 * M_PI_F * float(ring) / float(RINGS);
    const float about = 2.0 * M_PI_F * float(side) / float(SIDES);

    // A circle of radius 0.6 in the xy plane, centred 2.0 out along x,
    // then turned about the y axis.
    const float3 circle = float3(2.0 + 0.6 * cos(about), 0.6 * sin(about), 0.0);
    const float c = cos(around);
    const float s = sin(around);
    const float3 point = float3(circle.x * c, circle.y, circle.x * s);
    const float3 centre = float3(2.0 * c, 0.0, 2.0 * s);
    const float3 normal = normalize(point - centre);

    const float3 toward_light = normalize(float3(data[2], data[3], data[4]));
    const float4x4 view = look_at(float3(0.0, 5.0, 6.0), float3(0.0), float3(0.0, 1.0, 0.0));
    const float4x4 proj = perspective(M_PI_F / 4.0, data[0] / data[1], 0.25, 40.0);

    Varyings out;
    out.clip = proj * (view * float4(point, 1.0));
    out.brightness = 0.2 + 0.8 * saturate(dot(normal, toward_light));
    return out;
}

fragment float4 fragment_main(Varyings in [[stage_in]]) {
    return float4(in.brightness * float3(0.85, 0.9, 0.95), 1.0);
}
