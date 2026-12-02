"""Use the identical primary native evaluator on the second frozen panel."""
from anchors import HERE, load, save
from importlib.util import module_from_spec,spec_from_file_location
spec=spec_from_file_location("r80_native",HERE.parent/"grade.py")
grade=module_from_spec(spec)
spec.loader.exec_module(grade)
grade.HERE=HERE
grade.load=load
grade.save=save

if __name__=="__main__":
    grade.run()
