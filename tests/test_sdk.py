import tempfile
import unittest
from pathlib import Path
from c25cpp import Preprocessor
from c25system21 import main as build
from test_abi_execution import execute

ROOT = Path(__file__).resolve().parents[1]

def library(*names):
    pp = Preprocessor([ROOT/"include"])
    return "\n".join(pp.preprocess_file(ROOT/"libc"/name) for name in names)

class SDKTests(unittest.TestCase):
    def test_transform_projection(self):
        src = library("system21_math3d.c") + """
            int main() {
                int m[9]; int v[3]={10,20,30}; int t[3]={0,0,70};
                int o[3];
                s21_mat_identity(m);
                m[0]=0; m[1]=-16384; m[3]=16384; m[4]=0;
                s21_transform(o,m,v,t);
                if (o[0]!=-20 || o[1]!=10 || o[2]!=100) return 1;
                if (!s21_project(o,o,200,1)) return 2;
                if (o[0]!=-40 || o[1]!=20 || o[2]!=100) return 3;
                if (s21_project(o,v,200,31)) return 4;
                return 42;
            }
        """
        self.assertEqual(execute(src,limit=2000000,optimize=True,stack_words=512)[0],42)

    def test_mesh_output(self):
        src = library("system21_c67.c","system21_math3d.c","system21_mesh.c") + """
            int main(){
                int v[12]={-10,-10,0,-10,10,0,10,10,0,10,-10,0};
                unsigned f[5]={0x8001U,0,1,2,3};
                int m[9]; int t[3]={0,0,100};
                s21_mat_identity(m);
                if(s21_render_mesh(v,4U,f,1U,m,t,100,1)!=1) return 1;
                f[4]=4U;
                if(s21_render_mesh(v,4U,f,1U,m,t,100,1)!=-1) return 2;
                return 42;
            }
        """
        writes=[]
        self.assertEqual(execute(src,limit=2000000,optimize=True,stack_words=512,
                     io_read=lambda p:0,io_write=lambda p,v:writes.append((p,v)))[0],42)
        xyz=[-10,-10,100,-10,10,100,10,10,100,10,-10,100]
        self.assertEqual(writes,[(11,0),(12,0x8001)]+[(12,v&65535) for v in xyz]+[(11,1)])

    def test_idc_packet(self):
        src=library("system21_c67.c")+"""
            int main(){
                unsigned p[2]={17U,42U};
                if(!s21_send_packet(0xf000U,p,2U)) return 1;
                if(s21_shared_read(0xf000U)!=2U) return 2;
                if(s21_shared_read(0xf001U)!=17U || s21_shared_read(0xf002U)!=42U) return 3;
                if(s21_shared_read(0xf003U)!=65535U) return 4;
                if(s21_send_packet(0xffffU,p,2U)) return 5;
                return 42;
            }
        """
        # shared-read is a macro; preprocess the user source as well.
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/"main.c"; f.write_text('#include "system21_c67.h"\n'+src)
            src=Preprocessor([ROOT/"include"]).preprocess_file(f)
        writes=[]
        self.assertEqual(execute(src,optimize=True,io_write=lambda p,v:writes.append((p,v)))[0],42)
        self.assertEqual(writes,[(2,0x7000)])

    def test_slave_ports(self):
        src=library("system21_c67_slave.c")+"""
            int main(){
                unsigned v=0;
                int xyz[12]={1,2,3,4,5,6,7,8,9,10,11,12};
                if(!s21_slave_try_read(&v) || v!=42U) return 1;
                if(!s21_slave_draw_quad(0x8001U,xyz)) return 2;
                return 42;
            }
        """
        writes=[]
        self.assertEqual(execute(src,optimize=True,io_read=lambda p:{2:1,0:42,3:0}[p],
                   io_write=lambda p,v:writes.append((p,v)))[0],42)
        self.assertEqual(writes,[(0,13),(0,0x8001)]+[(0,i) for i in range(1,13)])

    def test_example_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            for role,example,data,stack in [
                ("master","system21_c67_quad.c","0x9000","512"),
                ("slave","system21_c67_slave_echo.c","0x200","256")]:
                with self.subTest(role=role):
                    self.assertEqual(build([str(ROOT/"examples"/example),"--role",role,
                        "--program-base","0x8000","--data-base",data,"--stack-words",stack,
                        "--with-sdk","-o",str(Path(tmp)/role)]),0)
