#version 300 es
precision highp float;
precision highp int;
uniform vec2 canvasSize, center, angles;
uniform mat3 camera;
uniform vec4 grid;
uniform float radius, flatten, resolution, weight;
uniform bool lines, smoothField, hasField, curves;
uniform vec2 limits;
uniform sampler2D coast, isolines, ramp;
uniform highp sampler2D firstField, secondField;
out vec4 color;
const float PI=3.141592654;
float cell(highp sampler2D field,ivec2 p){
 ivec2 size=textureSize(field,0);
 return texelFetch(field,ivec2((p.x+size.x)%size.x,clamp(p.y,0,size.y-1)),0).r;
}
float sampleValue(highp sampler2D field,vec2 pos){
 float base=cell(field,ivec2(floor(pos)));
 if(!smoothField||isnan(base))return base;
 vec2 r=pos-.5;
 ivec2 p=ivec2(floor(r));
 vec4 v=vec4(cell(field,p),cell(field,p+ivec2(1,0)),cell(field,p+ivec2(0,1)),cell(field,p+1));
 if(any(isnan(v)))return base;
 vec2 f=fract(r);
 return mix(mix(v.x,v.y,f.x),mix(v.z,v.w,f.x),f.y);
}
void main(){
 vec2 screen=vec2(gl_FragCoord.x,canvasSize.y-gl_FragCoord.y);
 vec2 px=(screen-center)*vec2(1.,-1.);
 vec2 p=px/radius;
 float d=length(p), aa=1.2/radius;
 if(d>1.+aa){color=vec4(0.);return;}
 float z=sqrt(max(0.,1.-dot(p,p)));
 vec3 world=camera*vec3(p,z);
 vec2 sphere=vec2(atan(world.x,world.z),asin(clamp(world.y,-1.,1.)));
 vec2 plane=angles+radians(px*resolution);
 sphere.x=angles.x+mod(sphere.x-angles.x+PI,2.*PI)-PI;
 vec2 ll=degrees(mix(sphere,plane,flatten));
 vec2 uv=vec2(fract(ll.x/360.+.5),clamp(.5-ll.y/180.,0.,1.));
 vec3 ocean=vec3(.025,.132,.195);
 vec2 pos=vec2(fract((ll.x-grid.x)/360.)*grid.z,(grid.y-ll.y)*grid.z/360.);
 if(hasField && pos.y>=0. && pos.y<grid.w){
  float temp=sampleValue(firstField,pos);
  if(weight>0.) temp=mix(temp,sampleValue(secondField,pos),weight);
  if(!isnan(temp)&&!isinf(temp)){
    ocean=texture(ramp,vec2(clamp((temp-limits.x)/(limits.y-limits.x),0.,1.),.5)).rgb;
  }
 }
 if(curves){vec4 line=texture(isolines,uv);ocean=mix(ocean,line.rgb,line.a);}
 vec4 land=texture(coast,uv);
 vec3 rgb=mix(ocean,land.rgb,land.a);
 if(lines){
   vec2 dist=abs(fract(ll/30.+.5)-.5)*30./max(fwidth(ll),vec2(.001));
   rgb=mix(rgb,vec3(.8,.91,1.),.31*(1.-smoothstep(.12,.9,min(dist.x,dist.y)))*smoothstep(.08,.36,z+flatten));
 }
 float coverage=1.-smoothstep(1.-aa,1.+aa,d);
 color=vec4(rgb*coverage,coverage);
}
