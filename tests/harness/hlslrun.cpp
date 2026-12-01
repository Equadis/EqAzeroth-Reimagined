// hlslrun: runs a compute shader (cs_5_0, entry "main") over an array of float4 on the WARP software rasteriser.
// It exists so the offline tests execute the REAL HLSL text of EqShaders and Comfy (flattened by tools/ear_hlsl.py) instead of a
// Python re-implementation. No game, no GPU and no window: D3D11 WARP only (D3D_DRIVER_TYPE_WARP).
//
//   hlslrun.exe <shader.hlsl> <in.f32> <out.f32> [constants.f32]
//
// Binding contract (the wrapper in tools/ear_hlsl.py emits it):
//   StructuredBuffer<float4>   gIn    : t0     one element per thread
//   RWStructuredBuffer<float4> gOut   : u0
//   cbuffer Cb : b0 { float4 gK[16]; }          optional constants (up to 16 float4), zero when no file is given
// <in.f32> is raw little-endian float32, 4 per element. <out.f32> has the same element count.
// Exit codes: 0 ok, 2 usage, 3 compile error (message on stderr), 4 device/runtime error.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <cstdio>
#include <cstdint>
#include <vector>

static bool ReadAll(const char* path, std::vector<uint8_t>& out)
{
    FILE* f = nullptr;
    if (fopen_s(&f, path, "rb") != 0 || !f) return false;
    fseek(f, 0, SEEK_END);
    const long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    out.resize(static_cast<size_t>(n));
    const bool ok = n == 0 || fread(out.data(), 1, out.size(), f) == out.size();
    fclose(f);
    return ok;
}

template <class T> static void Rel(T*& p) { if (p) { p->Release(); p = nullptr; } }

int main(int argc, char** argv)
{
    if (argc < 4) { fprintf(stderr, "usage: hlslrun shader.hlsl in.f32 out.f32 [constants.f32]\n"); return 2; }
    std::vector<uint8_t> src, in, kin;
    if (!ReadAll(argv[1], src) || !ReadAll(argv[2], in)) { fprintf(stderr, "cannot read inputs\n"); return 2; }
    if (argc > 4 && !ReadAll(argv[4], kin)) { fprintf(stderr, "cannot read constants\n"); return 2; }
    const UINT count = static_cast<UINT>(in.size() / 16);
    if (count == 0 || in.size() % 16) { fprintf(stderr, "input must be a non-empty multiple of 16 bytes\n"); return 2; }

    ID3DBlob *code = nullptr, *err = nullptr;
    HRESULT hr = D3DCompile(src.data(), src.size(), argv[1], nullptr, nullptr, "main", "cs_5_0", D3DCOMPILE_OPTIMIZATION_LEVEL3, 0, &code, &err);
    if (FAILED(hr))
    {
        fprintf(stderr, "COMPILE ERROR 0x%08lX\n%s\n", static_cast<unsigned long>(hr), err ? static_cast<const char*>(err->GetBufferPointer()) : "");
        return 3;
    }
    Rel(err);

    ID3D11Device* dev = nullptr;
    ID3D11DeviceContext* ctx = nullptr;
    D3D_FEATURE_LEVEL fl;
    hr = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0, nullptr, 0, D3D11_SDK_VERSION, &dev, &fl, &ctx);
    if (FAILED(hr)) { fprintf(stderr, "WARP device failed 0x%08lX\n", static_cast<unsigned long>(hr)); return 4; }

    ID3D11ComputeShader* cs = nullptr;
    hr = dev->CreateComputeShader(code->GetBufferPointer(), code->GetBufferSize(), nullptr, &cs);
    if (FAILED(hr)) { fprintf(stderr, "CreateComputeShader 0x%08lX\n", static_cast<unsigned long>(hr)); return 4; }

    D3D11_BUFFER_DESC bd = {};
    bd.ByteWidth = count * 16; bd.StructureByteStride = 16; bd.MiscFlags = D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
    bd.Usage = D3D11_USAGE_DEFAULT; bd.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA sd = { in.data(), 0, 0 };
    ID3D11Buffer *bin = nullptr, *bout = nullptr, *bread = nullptr, *bcb = nullptr;
    dev->CreateBuffer(&bd, &sd, &bin);
    bd.BindFlags = D3D11_BIND_UNORDERED_ACCESS;
    dev->CreateBuffer(&bd, nullptr, &bout);
    D3D11_BUFFER_DESC rd = {};
    rd.ByteWidth = count * 16; rd.Usage = D3D11_USAGE_STAGING; rd.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    dev->CreateBuffer(&rd, nullptr, &bread);
    float k[64] = {};
    for (size_t i = 0; i < kin.size() / 4 && i < 64; ++i) memcpy(&k[i], kin.data() + i * 4, 4);
    D3D11_BUFFER_DESC cd = {};
    cd.ByteWidth = sizeof k; cd.Usage = D3D11_USAGE_DEFAULT; cd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
    D3D11_SUBRESOURCE_DATA ksd = { k, 0, 0 };
    dev->CreateBuffer(&cd, &ksd, &bcb);
    if (!bin || !bout || !bread || !bcb) { fprintf(stderr, "buffer creation failed\n"); return 4; }

    ID3D11ShaderResourceView* srv = nullptr;
    ID3D11UnorderedAccessView* uav = nullptr;
    D3D11_SHADER_RESOURCE_VIEW_DESC srvd = {};
    srvd.Format = DXGI_FORMAT_UNKNOWN; srvd.ViewDimension = D3D11_SRV_DIMENSION_BUFFER; srvd.Buffer.NumElements = count;
    dev->CreateShaderResourceView(bin, &srvd, &srv);
    D3D11_UNORDERED_ACCESS_VIEW_DESC uavd = {};
    uavd.Format = DXGI_FORMAT_UNKNOWN; uavd.ViewDimension = D3D11_UAV_DIMENSION_BUFFER; uavd.Buffer.NumElements = count;
    dev->CreateUnorderedAccessView(bout, &uavd, &uav);
    if (!srv || !uav) { fprintf(stderr, "view creation failed\n"); return 4; }

    ctx->CSSetShader(cs, nullptr, 0);
    ctx->CSSetShaderResources(0, 1, &srv);
    ctx->CSSetUnorderedAccessViews(0, 1, &uav, nullptr);
    ctx->CSSetConstantBuffers(0, 1, &bcb);
    ctx->Dispatch((count + 63) / 64, 1, 1);
    ctx->CopyResource(bread, bout);
    D3D11_MAPPED_SUBRESOURCE m;
    hr = ctx->Map(bread, 0, D3D11_MAP_READ, 0, &m);
    if (FAILED(hr)) { fprintf(stderr, "Map failed 0x%08lX\n", static_cast<unsigned long>(hr)); return 4; }
    FILE* f = nullptr;
    if (fopen_s(&f, argv[3], "wb") != 0 || !f) { fprintf(stderr, "cannot write output\n"); return 4; }
    fwrite(m.pData, 1, static_cast<size_t>(count) * 16, f);
    fclose(f);
    ctx->Unmap(bread, 0);

    Rel(srv); Rel(uav); Rel(bin); Rel(bout); Rel(bread); Rel(bcb); Rel(cs); Rel(code); Rel(ctx); Rel(dev);
    return 0;
}
